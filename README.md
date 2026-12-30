# Lumen for Windows

Double-click **Lumen.cmd**. This workspace already has a Python environment and Chromium. For a fresh checkout, install Python 3.13, run Setup.cmd, and install Ollama and its local qwen3.5:2b model for natural-language features. Run the tests with `.\.venv\Scripts\python -m unittest -v`.

## First run

Click **+** beside Message and choose **Web brief**. Press **Enter** or click the up arrow. Use Shift + Enter for a new line. The bottom-left menu has Keyboard shortcuts, Report an issue and Settings. In Settings, open Data controls for Memory, History and Routines, Help & support for the Command guide, or Connectors for cloud ordering. Inspect the proposed destination, approve the visit, then approve the page summary. Approve the final note only if you want the text written to disk. Deny stops the run. Save routine after a successful run to reuse those steps without asking the model to plan again. Loading a routine still requires pressing the arrow and fresh approvals. Editing the input discards the saved plan.

Use **Command guide** for supported actions. Use one command per line, or describe a task to local Qwen. For example, try these lines together.

    remember I prefer a three-bullet overview
    personal Explain the benefits of a regular backup
    note $result

Personal uses up to 6,000 characters of newest saved memories. Ask ignores memory. Only note accepts $result. It copies the preceding output as text. Search sends your query to Google and may offer Bing after a failed check. Link resolves a single matching accessible link and asks before navigating. Find scrolls to a matching element. Read and summarize use up to 10,000 characters of page text. Redirects may be blocked. Provide a direct HTTPS address. Focus and minimize prefer an exact window title and accept a unique partial title of at least three characters. Review the matched title before acting. Calculator verification expects an English window title.

## Choosing a browser

- **Open browser** lets Lumen use a temporary managed Chromium window. Choose **Settings → Browser → Managed browser → Google Chrome** to use installed Chrome with a separate temporary profile. Lumen does not attach to an existing Chrome profile.
- **My browser** opens the approved HTTPS address in your Windows default browser. Use this for sign-ins your usual browser already supports. You finish the task manually. Lumen cannot inspect that tab or verify completion. **Prefer my default browser** makes this the primary choice on guided jobs and stops ordinary web plans at the handoff. Gmail draft links have their own separate confirmation.
- **Reuse guided sign-ins until exit** is optional. Within a chat, jobs with the same workflow and starting site share a temporary session in new tabs. A site may still ask for sign-in. Clearing the browser session closes managed tabs and discards that temporary session. Changes to browser settings can close managed tabs. Your normal browser is unaffected.
- If a guided tab requests human verification, complete it yourself and choose **Check again**. If access is refused, Lumen may offer a manual handoff to the original URL. It does not replay a submission, solve challenges or transfer credentials. Lumen stops on a detected rate limit. Some sites restrict automation and may also decline a normal browser visit.

## Guided browser tasks

### Movies and nearby cinemas

Use **+ → Book or reserve → Movie** or type “Book 2 tickets for Avengers Doomsday tomorrow in Bengaluru on BookMyShow”. Check the language, format, date in India and ticket count. The default is one ticket, English 2D, today. No seats are held.

Use **Use Windows location once** or enter approximate latitude and longitude. Windows may ask for permission. The point stays local to Lumen for distance calculations. Save it only if desired. **Forget saved location** removes the preference. Without a starting point, results stay in provider order.

**City catalogue** looks for an exact film title and verifies the language and format. The comparison can read up to 20 cinema map links. With a Bengaluru starting point, **Cinema pages** also offers a limited directory of five venues and reads their live schedules independently. All distances are straight-line estimates, and other cinemas can be closer. Select a venue in the result picker. Lumen can open the schedule or save the comparison in a plain-text Notepad file after approval. Check seat availability, fees and payment on BookMyShow. If access is blocked, Lumen can offer an approved handoff to the default browser.

### Other tasks

Click **+ → Email with Gmail** or **+ → Book or reserve**. You can also type a request in chat.

    Draft an email to guest@example.org thanking them for the meeting
    Book a hotel in Pune for two guests
    Reserve a table for four at a restaurant
    Book a train from Mumbai to Pune
    Find a flight from Bengaluru to Delhi
    Schedule an appointment for a haircut

Use **Fill empty fields locally** to ask local Qwen for suggestions from a typed request. Review and edit the result. Lumen does not use a model to select the recipient, choose the provider URL or decide whether to submit. Switch back to Lumen for each approval. Deny stops the job. Browser windows remain available for manual use until you close them or clear the session.

**Gmail drafts** stay editable in the task window until you close it. Choose Open Gmail in default browser and check the signed-in account. For privacy, copy individual fields into Gmail Compose. Windows clipboard history or sync may retain copied content. Alternatively, choose Review draft and approve a prefilled link. This puts draft details in the URL, which can appear in browser history or sync. Gmail may autosave the draft. Check the sender, recipient and saved status yourself. The regular browser is outside Lumen’s control.

The optional automated send workflow uses a separate browser session and requires another approval before sending. Google may reject sign-in there. Leave that option off for drafts. Only the automated workflow can check the visible Google Account label. Always check the actual sending alias.

**Bookings** accept a direct HTTPS provider page. Leaving it blank opens Booking.com (one room, adult guests), Google Flights (adult passengers), ixigo (train), or Bing (restaurant or appointment discovery). Check the dates and counts shown by the provider. On supported ixigo, Practo, Zomato and OpenTable search pages, Inspect form can enter search text one field at a time. Choose each suggestion yourself. These pages finish with manual handoff. The dedicated contact fields are omitted from that search. Choose a provider and option yourself. Inspect form checks the newest tab for visible standard inputs with matching English labels. Review the destination and fields before filling. A provider can save data on entry. Lumen can search availability and submit simple no-fee reservations when it recognizes a matching form, after separate approval. Check the provider and all terms yourself. Price detection is heuristic. Use manual checkout for payments, custom calendars, passenger details, verification challenges and unsupported forms. Check confirmation looks for visible English confirmation text and does not independently verify the provider's records.

**Privacy and verification**. Guided tasks are excluded from cloud ordering and routines. Lumen history records the category and outcome only. A provider may retain data you approve. Use Settings → Browser to disable either workflow or clear sessions. If an action is unverified, inspect Gmail Sent or the provider's reservations before trying again. The browser tests use simulated pages in Chromium. Live provider behavior can change.

## Control and privacy

- The visible Chromium window uses an isolated temporary session. The activity panel shows proposed steps, approvals, results and failures. Pause holds the next checkpoint. Take over or Ctrl+Alt+F9 cancels the remaining steps. Requests already sent, native launches and model generation may finish. Hover over Take over to check the shortcut status. Closing Lumen ends its managed browser session.
- Treat page text and AI responses as untrusted. Check proposed destinations and actions independently. Guided email and booking actions are separate from the model planner. Lumen cannot prevent a visited site from making its own network requests or guarantee that a site is safe.
- Side chats shows local task titles. Use Ctrl+B to hide the list before sharing your screen. Task text, results, memories and routines go into %LOCALAPPDATA%\LumenDesk\vault.db as Windows DPAPI-protected records. Entry types and IDs are visible. Other software running as your Windows user may decrypt them. Deleting a memory does not remove prior history. Remove those entries separately. Notepad files are ordinary plaintext in that directory and stay after deleting history. Avoid entering passwords or tokens. Lumen has no credential importer or password store.
- Local inference uses the loopback Ollama service. Cloud ordering is off by default. For multi-step tasks without detected page or result dependencies it can ask kimi-k2.6:cloud through Ollama to order action names only. Review the exact prompt before transmission. This reveals action categories and provider connection metadata. Arguments, memory, page text and history are excluded. The response must be a permutation of existing steps. Cloud use requires Ollama sign-in. Provider authentication stays with Ollama.
- Verification checks observable results such as URL, HTTP status, page body, file contents and window state. It cannot establish factual correctness of model answers. No guarantee is made about unrelated applications or localized Windows versions.


## Workspace

- Chat keeps Main chat and separate side chats. Ctrl+N starts a side chat. Drafts last until you close Lumen. Previous tasks without a thread are shown as separate side chats.
- Ctrl+K searches locally saved tasks, message text, goals, milestones, space titles and Library filenames. Open a result with Enter. Escape dismisses search.
- Goals saves your milestone checklist and shows progress. Plan with Lumen prepares an editable prompt for local AI.
- Library groups files in the Lumen data directory. It excludes the private database. System files lists JSON, XML, log and ZIP files. Select several entries and press Ctrl+C to copy their names.
- Add Space creates a named local chat. Open saved spaces from Library → Spaces.

The blank avatar is intentional. WhatsApp is a disconnected placeholder. The mic shows Windows dictation instructions. No Muse data is imported.

