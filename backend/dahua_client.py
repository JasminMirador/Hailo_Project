import re
from typing import Any, Dict, List
import httpx


class DahuaClient:
    """Lightweight async client for Dahua NVR HTTP CGI & RTSP URLs."""

    def __init__(
        self,
        ip: str,
        username: str,
        password: str,
        port: int = 80,
        rtsp_port: int = 554,
        timeout: float = 10.0,
    ) -> None:
        self.ip = ip
        self.port = port
        self.rtsp_port = rtsp_port
        self.username = username
        self.password = password
        self.base_url = f"http://{ip}:{port}"
        self.auth = httpx.DigestAuth(username, password)
        self.timeout = timeout

    def build_live_rtsp(self, channel: int, subtype: int = 1) -> str:
        """Build Dahua RTSP live URL (subtype=1 is sub-stream, recommended for NPU)."""
        return (
            f"rtsp://{self.username}:{self.password}@{self.ip}:{self.rtsp_port}"
            f"/cam/realmonitor?channel={channel}&subtype={subtype}"
        )

    def build_playback_rtsp(
        self, channel: int, start_time: str, end_time: str
    ) -> str:
        """Build Dahua RTSP playback URL. Times formatted as YYYY_MM_DD_HH_MM_SS."""
        return (
            f"rtsp://{self.username}:{self.password}@{self.ip}:{self.rtsp_port}"
            f"/cam/playback?channel={channel}&starttime={start_time}&endtime={end_time}"
        )

    async def fetch_cameras(self) -> List[Dict[str, Any]]:
        """Fetch connected camera channels from Dahua NVR via ChannelTitle + getCameraState."""
        title_url = f"{self.base_url}/cgi-bin/configManager.cgi?action=getConfig&name=ChannelTitle"
        state_url = f"{self.base_url}/cgi-bin/LogicDeviceManager.cgi?action=getCameraState"
        async with httpx.AsyncClient(auth=self.auth, timeout=self.timeout) as client:
            resp = await client.get(title_url)
            resp.raise_for_status()
            text = resp.text

            # Check which channels are actually Connected
            connected_channels: set[int] | None = None
            try:
                r_state = await client.get(state_url)
                if r_state.status_code == 200 and "connectionState" in r_state.text:
                    connected_channels = set()
                    for line in r_state.text.splitlines():
                        m = re.match(
                            r"states\[(\d+)\]\.connectionState=Connected",
                            line.strip(),
                            re.I,
                        )
                        if m:
                            connected_channels.add(int(m.group(1)) + 1)
            except httpx.HTTPError:
                pass

        # Parse lines like: table.ChannelTitle[0].Name=Front Gate
        cameras: List[Dict[str, Any]] = []
        pattern = re.compile(r"table\.ChannelTitle\[(\d+)\]\.Name=(.+)")
        for line in text.splitlines():
            match = pattern.search(line.strip())
            if match:
                idx = int(match.group(1))
                channel = idx + 1  # Dahua RTSP channels are 1-based
                name = match.group(2).strip() or f"Camera {channel}"
                if connected_channels is not None and channel not in connected_channels:
                    continue
                cameras.append(
                    {
                        "channel": channel,
                        "name": f"D{channel} - {name}",
                        "rtsp_url": self.build_live_rtsp(channel, subtype=1),
                    }
                )
        return cameras

    async def search_recordings(
        self, channel: int, start_time: str, end_time: str, max_results: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Search recordings on Dahua NVR using mediaFileFind.cgi.
        start_time / end_time format: 'YYYY-MM-DD HH:MM:SS'
        """
        async with httpx.AsyncClient(auth=self.auth, timeout=self.timeout) as client:
            # 1. Create finder
            r1 = await client.get(
                f"{self.base_url}/cgi-bin/mediaFileFind.cgi?action=factory.create"
            )
            r1.raise_for_status()
            obj_match = re.search(r"result=(\d+)", r1.text)
            if not obj_match:
                return []
            object_id = obj_match.group(1)

            try:
                # 2. Start find (Dahua requires %20 for space and literal ':' in timestamps)
                st_q = start_time.replace(" ", "%20")
                et_q = end_time.replace(" ", "%20")
                find_url = (
                    f"{self.base_url}/cgi-bin/mediaFileFind.cgi?action=findFile"
                    f"&object={object_id}"
                    f"&condition.Channel={channel}"
                    f"&condition.StartTime={st_q}"
                    f"&condition.EndTime={et_q}"
                )
                r2 = await client.get(find_url)
                if r2.status_code == 400:
                    st_rtsp = start_time.replace("-", "_").replace(" ", "_").replace(":", "_")
                    et_rtsp = end_time.replace("-", "_").replace(" ", "_").replace(":", "_")
                    return [
                        {
                            "channel": channel,
                            "StartTime": start_time,
                            "EndTime": end_time,
                            "playback_rtsp": self.build_playback_rtsp(channel, st_rtsp, et_rtsp),
                        }
                    ]
                r2.raise_for_status()

                # 3. Fetch next file batch
                r3 = await client.get(
                    f"{self.base_url}/cgi-bin/mediaFileFind.cgi?action=findNextFile"
                    f"&object={object_id}&count={max_results}"
                )
                r3.raise_for_status()
                return self._parse_recordings(r3.text, channel)
            finally:
                # 4. Close & destroy finder
                await client.get(
                    f"{self.base_url}/cgi-bin/mediaFileFind.cgi?action=factory.close&object={object_id}"
                )
                await client.get(
                    f"{self.base_url}/cgi-bin/mediaFileFind.cgi?action=factory.destroy&object={object_id}"
                )

    def _parse_recordings(self, raw: str, channel: int) -> List[Dict[str, Any]]:
        items: Dict[int, Dict[str, Any]] = {}
        for line in raw.splitlines():
            m = re.match(r"items\[(\d+)\]\.(\w+)=(.+)", line.strip())
            if not m:
                continue
            idx = int(m.group(1))
            key = m.group(2)
            val = m.group(3).strip()
            items.setdefault(idx, {"channel": channel})[key] = val

        results: List[Dict[str, Any]] = []
        for idx in sorted(items.keys()):
            rec = items[idx]
            st = rec.get("StartTime", "")
            et = rec.get("EndTime", "")
            st_rtsp = st.replace("-", "_").replace(" ", "_").replace(":", "_")
            et_rtsp = et.replace("-", "_").replace(" ", "_").replace(":", "_")
            rec["playback_rtsp"] = (
                self.build_playback_rtsp(channel, st_rtsp, et_rtsp)
                if st_rtsp and et_rtsp
                else ""
            )
            results.append(rec)
        return results
