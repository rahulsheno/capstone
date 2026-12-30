"""Read-only BookMyShow discovery. No showtime, seat or checkout clicks."""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from math import radians,cos,sin,asin,sqrt
import re
from urllib.parse import urlsplit,parse_qs,urlencode
from playwright.sync_api import Error as BrowserError
from browser_tasks import StopJob,blocked_page,page_origin
from preferences import check_url
from browser_access import classify

class ListingUnavailable(StopJob):
    pass

BMS="https://in.bookmyshow.com"
IST=timezone(timedelta(hours=5,minutes=30))
LANGUAGES=("English","Hindi","Kannada","Tamil","Telugu","Malayalam","Marathi","Bengali","Punjabi")
FORMATS=("2D","3D","IMAX 2D","IMAX 3D","4DX 3D","DOLBY CINEMA 3D")
KEYS=("Movie","City","Date","Language","Format","Tickets","Origin")
CITY={"bangalore":"bengaluru","bombay":"mumbai","delhi":"national-capital-region-ncr","delhi-ncr":"national-capital-region-ncr"}
# Public venue identifiers observed on the city listings. No cached schedules.
VENUES={"bengaluru":{
    "GPMY":"gopalan-mall-sirsi-circle",
    "SRPJ":"sri-renuka-prasanna-theatre-j-p-nagar",
    "SSNR":"swagath-shankarnag-onyx-led-cinema-mg-road",
    "MKBG":"mukunda-4k-dolby-atmos-msnagar",
    "PVWW":"pvr-vr-bengaluru-whitefield-road",
}}

def now():
    return datetime.now(IST)

def norm(s):
    return re.sub(r"[^\w]+"," ",s.casefold()).strip()

def parse_request(text):
    text=re.sub(r"\bbook\s*my\s*show\b","BookMyShow",text,flags=re.I)
    name=re.search(r"(?:BookMyShow\s+for|tickets?\s+for|(?:watch|see|movie|film)\s+)(.+)",text,re.I) or re.search(r"\bbook\s+(.+)",text,re.I)
    title=""
    if name:
        title=re.split(r"\s+(?:at|near|on|in|tomorrow|today|tonight|for|with|this)\b",name[1].strip(),maxsplit=1,flags=re.I)[0].strip(' ".,')
    if re.search(r"\bavengers[\s:–-]+dooms?days?\b",text,re.I):
        title="Avengers: Doomsday"
    if re.search(r"bookmyshow|tickets?|nearest|booking",title,re.I):
        title=""
    city=re.search(r"\bin\s+([A-Za-z][A-Za-z\s-]{2,28}?)(?=\s+(?:on|tomorrow|today|tonight|for|at|english|hindi|kannada|tamil|telugu|malayalam|marathi|bengali|punjabi|2d|3d|imax|4dx|dolby)\b|[,.!?]|$)",text,re.I)
    day=re.search(r"\b\d{4}-\d\d-\d\d\b",text)
    tickets=re.search(r"\b(\d{1,2})\s*(?:seats?|tickets?|people)\b",text,re.I)
    def pick(choices):
        return next((x for x in sorted(choices,key=len,reverse=True) if re.search(r"\b"+re.escape(x)+r"\b",text,re.I)),choices[0])
    city_val=city[1].strip(" .,").title() if city else ""
    if city_val.lower() in ("the","a","an","my","our"):
        city_val=""
    return dict(Movie=title,City=city_val,
                Date=day[0] if day else str(now().date()+timedelta(days=int("tomorrow" in text.lower()))),
                Language=pick(LANGUAGES),Format=pick(FORMATS),Tickets=tickets[1] if tickets else "1",Origin="")


def parse_request_ai(text, options=None):
    """Parse arbitrary movie queries with the configured local LLM, falling back to regex."""
    import json
    from core import LOCAL, infer
    base = parse_request(text)
    if base["Movie"] and base["City"]:
        return base
    if not options or not options.get("local_ai", True):
        return base
    model = options.get("local_model", LOCAL) or LOCAL
    prompt = (
        f"Today in India is {now().date().isoformat()}. Extract movie booking fields as JSON with keys "
        f"{json.dumps(list(KEYS[:-1]))}. Leave unknown values empty. Use YYYY-MM-DD for Date. "
        f"Valid languages: {list(LANGUAGES)}. Valid formats: {list(FORMATS)}. Request:\n{text}"
    )
    try:
        data = json.loads(infer(model, prompt, True))
        if isinstance(data, dict):
            for k in KEYS[:-1]:
                val = str(data.get(k, "")).strip()
                if val and not base.get(k):
                    base[k] = val
    except Exception:
        pass
    return base

def coordinates(text):
    if not text:
        return None
    if re.fullmatch(r"-?\d{1,3}(?:\.\d+)?\s*,\s*-?\d{1,3}(?:\.\d+)?",text):
        lat,lon=map(float,text.split(","))
        if abs(lat)<=90 and abs(lon)<=180:
            return lat,lon
    raise ValueError("Use latitude, longitude or leave the starting point blank.")

def distance(a,b):
    lat,lon=map(radians,a)
    y,x=map(radians,b)
    return 12742*asin(sqrt(min(1,sin((lat-y)/2)**2+cos(lat)*cos(y)*sin((lon-x)/2)**2)))

def city_slug(city):
    cleaned=city.strip().rstrip(".,!?").lower()
    slug=re.sub(r"[\s-]+","-",cleaned).strip("-")
    return CITY.get(slug,slug)

def validate_movie(job):
    f=job.fields
    if job.send or job.url or set(f)!=set(KEYS):
        raise ValueError("Use the BookMyShow movie form.")
    if not norm(f["Movie"]) or not re.fullmatch(r"[a-z][a-z-]{1,59}",city_slug(f["City"])):
        raise ValueError("Enter a movie and BookMyShow city.")
    if f["Language"] not in LANGUAGES or f["Format"] not in FORMATS:
        raise ValueError("Choose a listed language and format.")
    if not re.fullmatch(r"[1-9]|10",f["Tickets"]):
        raise ValueError("Choose 1–10 tickets.")
    day=datetime.strptime(f["Date"],"%Y-%m-%d").date()
    if day<now().date() or str(day)!=f["Date"]:
        raise ValueError("Enter today or a future date in YYYY-MM-DD.")
    coordinates(f["Origin"])
    return BMS+"/explore/movies-"+city_slug(f["City"])

def movie_link(page,f):
    links=page.locator('a[href*="/movies/"]:visible').evaluate_all(
        "els=>els.map(e=>[e.innerText,e.href])")
    city=city_slug(f["City"])
    for name,url in links:
        if norm(name.split("\n")[0])!=norm(f["Movie"]):
            continue
        m=re.fullmatch(re.escape(BMS)+r"/movies/(?:(?:"+city+r")/)?([a-z0-9-]+)/(ET\d+)",url,re.I)
        if m:
            return f"{BMS}/movies/{city}/{m[1]}/{m[2]}"
    return None

def check_site(page,options):
    if page_origin(page,options)!=BMS:
        raise StopJob("BookMyShow needs your attention. Check the open tab. No ticket was selected.")
    if blocked_page(page):
        raise ListingUnavailable("BookMyShow requested a manual check.")

def visit(page,url,gate,options):
    gate.check()
    check_url(options,url)
    if not url.startswith(BMS+"/"):
        raise StopJob("Unexpected provider. Stopped before navigation.")
    r=page.goto(url,wait_until="domcontentloaded",timeout=20000)
    gate.check()
    if not r or not r.ok:
        if r and r.status==429:
            raise StopJob(str(classify(429,"","")))
        raise ListingUnavailable(f"BookMyShow did not return a listing (HTTP {r.status if r else 'unknown'}).")
    check_site(page,options)

def choose_format(page,f,gate,options):
    check_site(page,options)
    if not any(norm(t)==norm(f["Movie"]) for t in page.locator("body").inner_text().splitlines()[:40]):
        raise StopJob("Movie title could not be verified. Check the listing in the browser.")
    book=page.get_by_text("Book tickets",exact=True).filter(visible=True)
    if not book.count():
        raise StopJob("No ticket listings visible for this movie. Check its release or booking status.")
    gate.check()
    original=page.url
    page.wait_for_timeout(1800)
    gate.check()
    if page.url!=original:
        raise StopJob("The listing changed. Check the open tab.")
    book.first.click()
    page.wait_for_timeout(1300)
    if "/buytickets/" in page.url:
        return
    buttons=page.get_by_role("button",name=f["Format"],exact=True)
    matches=[]
    for loc in buttons.all():
        if loc.evaluate("""(el,lang)=>{for(let i=0;i<3 && el;i++,el=el.parentElement){
            if(el.innerText.split('\\n')[0].trim().toLowerCase()===lang)return true
        }return false}""",f["Language"].lower()):
            matches.append(loc)
    if len(matches)!=1:
        raise StopJob("This language and format could not be identified. Choose a listed version in the browser.")
    check_site(page,options)
    gate.check()
    matches[0].click()
    page.wait_for_url("**/buytickets/**",timeout=9000)

def dated_url(url,f):
    city=city_slug(f["City"])
    u=urlsplit(url)
    if u.scheme!="https" or u.netloc!="in.bookmyshow.com" or not re.fullmatch(
            r"/movies/"+city+r"/[a-z0-9-]+/buytickets/ET\d+/\d{8}",u.path,re.I):
        raise StopJob("The movie or city changed. Check BookMyShow manually.")
    q=parse_qs(u.query)
    safe={k:q[k][0] for k in ("etCodes","language","refEventCode") if k in q and re.fullmatch(r"[\w,-]+",q[k][0])}
    return BMS+u.path[:-8]+f["Date"].replace("-","")+("?" + urlencode(safe) if safe else "")

@dataclass
class Cinema:
    name:str
    url:str
    times:list
    km:float|None=None

def read_rows(page,f):
    # Use the nearest shared container for a cinema link and its time buttons.
    rows=page.locator('a[href*="/cinemas/"][href*="/buytickets/"]').evaluate_all(r"""links=>links.map(a=>{
        let e=a;
        for(let i=0;i<12 && e;i++,e=e.parentElement){
            if(e.querySelectorAll('a[href*="/cinemas/"][href*="/buytickets/"]').length>1)break;
            const times=[...e.querySelectorAll('[role="button"][aria-label],button[aria-label]')]
               .filter(b=>b.getClientRects().length&&!b.disabled&&b.getAttribute("aria-disabled")!=="true")
               .map(b=>b.getAttribute('aria-label').trim()).filter(t=>/^\d{1,2}:\d\d [AP]M$/.test(t));
            if(times.length)return [a.href,a.innerText.trim()||e.innerText.trim().split('\n')[0],times];
        }
    }).filter(Boolean)""")
    day=f["Date"].replace("-","")
    pattern=re.escape(BMS)+"/cinemas/"+city_slug(f["City"])+r"/[a-z0-9-]+/buytickets/[A-Z0-9]+/"+day
    for url,name,times in rows:
        if not re.fullmatch(pattern,url,re.I) or not name or len(name)>125:
            continue
        valid=[]
        for t in times:
            try:
                when=datetime.strptime(day+" "+t,"%Y%m%d %I:%M %p").replace(tzinfo=IST)
                if when>now():
                    valid.append(t)
            except ValueError:
                pass
        if valid:
            yield Cinema(name,url,list(dict.fromkeys(valid)))

def showtimes(page,f,gate,options):
    check_site(page,options)
    text=page.locator("body").inner_text()
    if not any(norm(t.split(" - (")[0])==norm(f["Movie"]) for t in text.splitlines()[:35]) or (
            f["Language"]+" - "+f["Format"]).lower() not in text.lower().splitlines():
        raise StopJob("The requested movie, language or format was not verified on the schedule. Review the open tab.")
    found={}
    for _ in range(16):
        gate.check()
        if page.url!=dated_url(page.url,f):
            raise StopJob("Schedule changed. Review the date in the browser.")
        before=len(found)
        for c in read_rows(page,f):
            found[c.url]=c
        if len(found)==before or len(found)>=60:
            break
        page.evaluate("window.scrollBy(0,Math.max(400,innerHeight*0.8))")
        page.wait_for_timeout(200)
    page.evaluate("window.scrollTo(0,0)")
    return list(found.values())

def venue_point(page):
    for href in page.locator('a[href*="maps.google."]').evaluate_all("els=>els.map(a=>a.href)"):
        u=urlsplit(href)
        if u.hostname in ("maps.google.co.in","maps.google.com"):
            try:
                point=coordinates(parse_qs(u.query).get("q",[""])[0].rstrip(")"))
                if point:
                    return point
            except ValueError:
                pass

def venue_times(text,f):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    times=[]
    for i,title in enumerate(lines[:-2]):
        if norm(re.sub(r"\s*\((?:UA[\d+]*|U|A|S)\)$","",title))!=norm(f["Movie"]):
            continue
        if norm(lines[i+1]+" "+lines[i+2])!=norm(f["Language"]+" "+f["Format"]):
            continue
        for s in lines[i+3:]:
            if re.search(r"\([^)]*\)$",s) or s.startswith(("HomeCinemas","List your Show")):
                break
            if re.fullmatch(r"\d{1,2}:\d\d [AP]M",s):
                try:
                    when=datetime.strptime(f["Date"]+" "+s,"%Y-%m-%d %I:%M %p").replace(tzinfo=IST)
                except ValueError:
                    continue
                if when>now():
                    times.append(s)
            elif not re.fullmatch(r"[A-Z0-9 .+/-]{1,40}",s):
                break
    return list(dict.fromkeys(times))

def directory_search(page,f,options,gate,log,venues):
    city=city_slug(f["City"])
    day=f["Date"].replace("-","")
    origin=coordinates(f["Origin"])
    found=[]
    log("Step 2 of 4   /   Read individual BookMyShow cinema schedules")
    for code,slug in venues.items():
        gate.check()
        url=f"{BMS}/cinemas/{city}/{slug}/buytickets/{code}/{day}"
        try:
            visit(page,url,gate,options)
            if page.url.split("?")[0]!=url:
                continue
            text=page.locator("body").inner_text()
            times=venue_times(text,f)
            name=page.title().split(" | ")[0][:110]
            if times and name in text:
                point=venue_point(page)
                found.append(Cinema(name,url,times,distance(origin,point) if point else None))
                log("Matched · "+name+" · "+", ".join(times))
            else:
                log("No verified match · "+slug.replace("-"," "))
        except (ListingUnavailable,BrowserError):
            if not found:
                raise
            log("A cinema page was unavailable. Stopped here with partial results.")
            break
    log("Step 3 of 4   /   Check exact movie, date, language and format")
    if not found:
        raise StopJob("No matching performances verified in the starter directory. Try the full city catalogue.")
    log("Step 4 of 4   /   Rank verified listings by distance")
    return sorted(found,key=lambda c:c.km if c.km is not None else float("inf"))

def rank(cinemas,origin,context,options,gate,log):
    # Fetch only public cinema pages. The origin never enters a network request.
    tab=context.new_page()
    try:
        for i,c in enumerate(cinemas[:20],1):
            gate.check()
            log(f"Checking cinema {i} of {min(20,len(cinemas))} · {c.name}")
            try:
                visit(tab,c.url,gate,options)
                if tab.url.split("?")[0]!=c.url:
                    continue
                point=venue_point(tab)
                if point:
                    c.km=distance(origin,point)
            except ListingUnavailable as exc:
                log(str(exc)+" Stopped distance checks. Partial results only.")
                break
            except BrowserError:
                continue
    finally:
        if not tab.is_closed():
            tab.close()
    cinemas.sort(key=lambda c:c.km if c.km is not None else float("inf"))

def handoff(url,reason,options,gate,review):
    import os
    check_url(options,url)
    if not url.startswith(BMS+"/") or options["blocked_apps"]:
        raise StopJob(reason+" Check the browser manually.")
    if review(reason+"\n\nOpen this public listing in your normal browser? It may use your signed-in account. Lumen cannot verify it there. No seats will be selected.\n"+url,
              ["Open listing","Finish"])=="Open listing":
        gate.check()
        try:
            os.startfile(url)
        except OSError:
            raise StopJob("Windows could not open your default browser.")
        return "Manual handoff","Requested the listing in your default browser. Check the date and format."
    return "Unverified","No seats selected."

def run_movie(page,job,options,gate,review,log,engine):
    try:
        return discover(page,job,options,gate,review,log,engine)
    except (ListingUnavailable,BrowserError) as exc:
        url=job.validate()
        if not page.is_closed() and "/movies/" in page.url and "/buytickets/" in page.url:
            url=dated_url(page.url,job.fields)
        return handoff(url,str(exc) if isinstance(exc,ListingUnavailable) else "Could not verify the page.",options,gate,review)

def discover(page,job,options,gate,review,log,engine):
    f=job.fields
    check_site(page,options)
    log("Step 1 of 4   /   Check the city and choose a listing source")
    venues=VENUES.get(city_slug(f["City"]))
    if venues and f["Origin"]:
        choice=review(f"Choose how to find {f['Movie']}.\n\nCinema pages compares up to {len(venues)} venues from the limited local directory. It reads live showtimes and map links. City catalogue checks the movie’s schedule across the city. Coordinates stay local.",
                      ["Cinema pages","City catalogue"])
        if choice=="Cinema pages":
            cinemas=directory_search(page,f,options,gate,log,venues)
            return present(page,f,cinemas,options,gate,review,log,engine,None)
    link=movie_link(page,f)
    if not link:
        page.wait_for_timeout(1500)
        link=movie_link(page,f)
    if not link:
        raise StopJob("No exact title found in the visible city catalogue. Check the spelling or search in the open tab.")
    log("Step 2 of 4   /   Verify the listing and open the format picker")
    visit(page,link,gate,options)
    choose_format(page,f,gate,options)
    log("Step 3 of 4   /   Check showtimes for "+f["Date"])
    url=dated_url(page.url,f)
    for attempt in range(2):
        visit(page,url,gate,options)
        page.wait_for_timeout(800)
        if "something went wrong" not in page.locator("body").inner_text().lower():
            break
        if attempt:
            raise ListingUnavailable("BookMyShow could not return the schedule.")
        log("The schedule did not load. Retrying the read-only listing once.")
    cinemas=showtimes(page,f,gate,options)
    if not cinemas:
        raise StopJob("No upcoming showtime buttons verified. Try another day or format.")
    log("Step 4 of 4   /   Compare cinemas and upcoming showtimes")
    origin=coordinates(f["Origin"])
    if origin and review(f"Found {len(cinemas)} cinema listings. Open up to 20 public BookMyShow cinema pages to read map coordinates? Distances are calculated locally.",
                         ["Compare distances","Skip"])=="Compare distances":
        rank(cinemas,origin,page.context,options,gate,log)
    return present(page,f,cinemas,options,gate,review,log,engine,url)

def present(page,f,cinemas,options,gate,review,log,engine,url):
    mapped=sum(c.km is not None for c in cinemas)
    summary=f"{f['Movie']} · {f['City']} · {f['Date']} · {f['Language']} {f['Format']}\n"
    if url is None:
        summary+="Limited venue directory · Other cinemas may be closer.\n"
    summary+=(f"Straight-line distances for {mapped} of {len(cinemas)} listed cinemas. Closest mapped venues first."
              if mapped else "Distance unavailable. Showing cinemas in listing order.")
    summary+="\n\n"+"\n\n".join((f"{c.km:.1f} km · " if c.km is not None else "")+c.name+"\n"+"   ·   ".join(c.times) for c in cinemas[:10])
    summary+=f"\n\nCheck availability for {f['Tickets']} ticket(s), prices and seats in BookMyShow. Nothing reserved."
    log(summary)
    show="Show cinema" if url else "Open cinema"
    items=[(f"{c.km:.1f} km   ·   " if c.km is not None else "")+c.name+"   ·   "+"  /  ".join(c.times) for c in cinemas]
    actions=[show,"Finish"]
    if options["computer"] and options["files"] and "note" not in options["muted"] and "notepad.exe" not in options["blocked_apps"]:
        actions.insert(1,"Save to Notepad")
    while True:
        choice,index=review(summary+"\n\n"+("Scroll to the selected listing." if url else "Open a cinema and recheck its times.")+" No show will be selected.",actions,items)
        if not 0<=index<len(cinemas):
            raise StopJob("Choose a cinema first.")
        selected=cinemas[index]
        if choice=="Save to Notepad":
            engine.options=options
            log("Saved and opened · "+engine.step("note",summary,"",gate))
            actions.remove(choice)
            continue
        if choice==show:
            gate.check()
            check_site(page,options)
            if not url:
                c=selected
                visit(page,c.url,gate,options)
                if page.url!=c.url or venue_times(page.locator("body").inner_text(),f)!=c.times:
                    raise StopJob("The schedule changed. Check the open listing before choosing a time.")
                return "Showtimes ready","Rechecked · "+c.name+". Choose the time and seats yourself."
            if page.url!=url:
                raise StopJob("Schedule changed. Select your cinema manually.")
            target=page.locator('a[href*="/cinemas/"]').filter(visible=True)
            for _ in range(18):
                gate.check()
                matched=next((a for a in target.all() if a.evaluate("a=>a.href")==selected.url),None)
                if matched:
                    matched.evaluate("a=>a.scrollIntoView({block:'center'})")
                    if matched.evaluate("a=>a.getBoundingClientRect().top>=0 && a.getBoundingClientRect().top<innerHeight"):
                        return "Showtimes ready","In view · "+selected.name+". Select the time and seats yourself."
                    break
                page.evaluate("window.scrollBy(0,innerHeight*.8)")
                page.wait_for_timeout(180)
            raise StopJob("Could not verify the cinema in view. Check the schedule manually.")
        return "Showtimes ready","Comparison finished. No seats selected."


