"""One explicit Windows permission request. No continuous tracking."""
import asyncio
import threading


def locate(results):
    try:
        from winrt.windows.devices.geolocation import Geolocator,GeolocationAccessStatus
        from winrt.runtime import init_apartment,uninit_apartment
        access=Geolocator.request_access_async()  # Must start on the foreground UI thread.
    except Exception:
        results.append(None)
        return

    async def sample():
        if await access!=GeolocationAccessStatus.ALLOWED:
            return None
        fix=await Geolocator().get_geoposition_async()
        point=fix.coordinate.point.position
        return point.latitude,point.longitude,fix.coordinate.accuracy

    def work():
        try:
            init_apartment()
            try:
                result=asyncio.run(asyncio.wait_for(sample(),timeout=30))
            finally:
                uninit_apartment()
        except Exception:
            result=None
        results.append(result)
    threading.Thread(target=work,daemon=True).start()
