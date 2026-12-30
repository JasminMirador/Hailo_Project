import { useEffect, useState } from 'react'
import { Plus, Video, Calendar, Cpu, Trash2, Play, Square, Loader2, X, Bell, Users, ChevronDown, ChevronRight } from 'lucide-react'

export default function App() {
  const [nvrs, setNvrs] = useState([])
  const [cameras, setCameras] = useState([])
  const [selectedCam, setSelectedCam] = useState(null)
  const [models, setModels] = useState([])
  const [selectedModels, setSelectedModels] = useState([])
  const [analyticsOn, setAnalyticsOn] = useState(false)
  const [playbackAnalyticsOn, setPlaybackAnalyticsOn] = useState(false)
  const [streamStatus, setStreamStatus] = useState('loading')
  const [player, setPlayer] = useState({ mode: 'mjpeg', url: '' })
  const [playingRec, setPlayingRec] = useState(null)

  // Add NVR modal
  const [showAddNvr, setShowAddNvr] = useState(false)
  const [nvrForm, setNvrForm] = useState({
    name: '',
    ip: '',
    port: 80,
    rtsp_port: 554,
    username: 'admin',
    password: '',
  })
  const [nvrError, setNvrError] = useState('')
  const [loadingNvr, setLoadingNvr] = useState(false)

  // Recordings
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [recordings, setRecordings] = useState([])
  const [recError, setRecError] = useState('')
  const [loadingRec, setLoadingRec] = useState(false)
  const [showRecordings, setShowRecordings] = useState(true)
  const [events, setEvents] = useState([])
  const [expandedNvrs, setExpandedNvrs] = useState({})
  const [previewEvent, setPreviewEvent] = useState(null)
  const [alertFilter, setAlertFilter] = useState('all')

  const loadData = async () => {
    const [nRes, cRes, mRes] = await Promise.all([
      fetch('/api/nvrs'),
      fetch('/api/cameras'),
      fetch('/api/models'),
    ])
    setNvrs(await nRes.json())
    const cams = await cRes.json()
    setCameras(cams)
    if (!selectedCam && cams.length > 0) setSelectedCam(cams[0])
    setModels(await mRes.json())
  }

  useEffect(() => {
    loadData()
  }, [])

  useEffect(() => {
    if (!selectedCam) return
    setEvents([])
    const source = playingRec ? 'playback' : 'live'
    const fetchEvents = () => {
      fetch(`/api/cameras/${selectedCam.id}/events?source=${source}`)
        .then((r) => r.json())
        .then((data) => setEvents(Array.isArray(data) ? data : []))
        .catch(() => {})
    }
    fetchEvents()
    if (!analyticsOn && !playbackAnalyticsOn) return
    const timer = setInterval(fetchEvents, 2000)
    return () => clearInterval(timer)
  }, [selectedCam?.id, analyticsOn, playbackAnalyticsOn, playingRec?.playback_rtsp])

  useEffect(() => {
    if (!selectedCam) return
    setPlayingRec(null)
    setRecordings([])
    setRecError('')
    setFromDate('')
    setToDate('')
    setStreamStatus('loading')
    fetch(`/api/cameras/${selectedCam.id}/player`)
      .then((r) => r.json())
      .then((data) => setPlayer(data))
      .catch(() => setPlayer({ mode: 'mjpeg', url: `/api/cameras/${selectedCam.id}/stream` }))
  }, [selectedCam?.id])

  const playRecording = async (rec) => {
    if (!rec.playback_rtsp) return
    const res = await fetch('/api/playback/player', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rtsp_url: rec.playback_rtsp }),
    })
    if (res.ok) {
      const data = await res.json()
      setPlayingRec(rec)
      setPlaybackAnalyticsOn(false)
      setPlayer(data)
    }
  }

  const backToLive = () => {
    if (!selectedCam) return
    setPlayingRec(null)
    fetch(`/api/cameras/${selectedCam.id}/player`)
      .then((r) => r.json())
      .then((data) => setPlayer(data))
  }

  const handleAddNvr = async (e) => {
    e.preventDefault()
    setNvrError('')
    setLoadingNvr(true)
    try {
      const res = await fetch('/api/nvrs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(nvrForm),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to add NVR')
      setShowAddNvr(false)
      setNvrForm({ name: '', ip: '', port: 80, rtsp_port: 554, username: 'admin', password: '' })
      await loadData()
    } catch (err) {
      setNvrError(err.message)
    } finally {
      setLoadingNvr(false)
    }
  }

  const handleDeleteNvr = async (id) => {
    await fetch(`/api/nvrs/${id}`, { method: 'DELETE' })
    setSelectedCam(null)
    await loadData()
  }

  const handleDeleteCamera = async (e, id) => {
    e.stopPropagation()
    await fetch(`/api/cameras/${id}`, { method: 'DELETE' })
    if (selectedCam?.id === id) setSelectedCam(null)
    await loadData()
  }

  const fetchRecordings = async () => {
    if (!selectedCam || !fromDate || !toDate) return
    setLoadingRec(true)
    setRecError('')
    const fmt = (v) => v.replace('T', ' ') + ':00'
    try {
      const res = await fetch(
        `/api/cameras/${selectedCam.id}/recordings?start_time=${encodeURIComponent(
          fmt(fromDate),
        )}&end_time=${encodeURIComponent(fmt(toDate))}`,
      )
      const data = await res.json()
      if (!res.ok) {
        setRecordings([])
        setRecError(data.detail || 'Failed to fetch recordings')
        return
      }
      setRecordings(Array.isArray(data) ? data : [])
    } catch (err) {
      setRecordings([])
      setRecError(err.message)
    } finally {
      setLoadingRec(false)
    }
  }

  const toggleAnalytics = async () => {
    if (!selectedCam) return
    const isPlayback = !!playingRec
    const next = isPlayback ? !playbackAnalyticsOn : !analyticsOn
    await fetch(`/api/cameras/${selectedCam.id}/analytics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enabled: next,
        models: selectedModels,
        rtsp_url: isPlayback ? playingRec.playback_rtsp : null,
      }),
    })
    if (isPlayback) {
      setPlaybackAnalyticsOn(next)
    } else {
      setAnalyticsOn(next)
    }
  }

  const toggleModel = (name) => {
    setSelectedModels((prev) =>
      prev.includes(name) ? prev.filter((m) => m !== name) : [...prev, name],
    )
  }

  const filteredEvents = events.filter((ev) => {
    if (alertFilter === 'all') return true
    const d = (ev.details || '').toLowerCase()
    if (alertFilter === 'missing_helmet') return d.includes('helmet')
    if (alertFilter === 'missing_vest') return d.includes('vest')
    if (alertFilter === 'missing_gloves') return d.includes('gloves')
    if (alertFilter === 'missing_shoes') return d.includes('shoes')
    if (alertFilter === 'all_missing')
      return d.includes('helmet') && d.includes('vest') && d.includes('gloves') && d.includes('shoes')
    if (alertFilter === 'ppe_ok') return d.includes('ppe ok')
    return true
  })

  return (
    <div className="h-screen overflow-hidden flex bg-slate-50 text-slate-900">
      {/* Sidebar: NVRs & Cameras */}
      <aside className="w-72 border-r border-slate-200 p-4 flex flex-col gap-4 h-full overflow-hidden">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-bold tracking-tight">Mirador AI</h1>
          <button
            onClick={() => setShowAddNvr(true)}
            className="flex items-center gap-1 bg-[#F5E6D3] hover:bg-[#EAD6BC] text-stone-900 border border-[#E2CEB0] px-3 py-1.5 rounded-lg text-sm font-medium"
          >
            <Plus className="w-4 h-4" /> Add NVR
          </button>
        </div>

        <div className="flex-1 overflow-y-auto space-y-4">
          {nvrs.length === 0 && (
            <p className="text-sm text-slate-500">No NVRs added yet. Click "Add NVR" to start.</p>
          )}
          {nvrs.map((nvr) => {
            const isOpen = !!expandedNvrs[nvr.id]
            return (
            <div key={nvr.id} className="bg-white rounded-lg p-3 border border-slate-200">
              <div
                onClick={() =>
                  setExpandedNvrs((prev) => ({ ...prev, [nvr.id]: !prev[nvr.id] }))
                }
                className="flex items-center justify-between cursor-pointer select-none"
              >
                <div className="flex items-center gap-2">
                  {isOpen ? (
                    <ChevronDown className="w-4 h-4 text-slate-500" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-slate-500" />
                  )}
                  <div>
                    <div className="font-semibold text-sm">{nvr.name}</div>
                    <div className="text-xs text-slate-500">{nvr.ip}</div>
                  </div>
                </div>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    handleDeleteNvr(nvr.id)
                  }}
                  className="text-slate-500 hover:text-red-400"
                  title="Delete NVR"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
              {isOpen && (
              <div className="space-y-1 mt-2">
                {cameras
                  .filter((c) => c.nvr_id === nvr.id)
                  .map((cam) => (
                    <div
                      key={cam.id}
                      onClick={() => {
                        setSelectedCam(cam)
                        setStreamStatus('loading')
                      }}
                      className={`group w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded text-left text-sm cursor-pointer ${
                        selectedCam?.id === cam.id
                          ? 'bg-[#F5E6D3] text-stone-900 font-medium'
                          : 'hover:bg-slate-100 text-slate-700'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <Video className="w-4 h-4 shrink-0" />
                        <span className="truncate">{cam.name}</span>
                      </div>
                      <button
                        onClick={(e) => handleDeleteCamera(e, cam.id)}
                        className="opacity-0 group-hover:opacity-100 text-slate-500 hover:text-red-400 shrink-0"
                        title="Remove camera"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
              </div>
              )}
            </div>
            )
          })}
        </div>
      </aside>

      {/* Main Content: Live View + Recordings */}
      <main className="flex-1 p-6 grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left: Live Stream + Analytics */}
        <section className="lg:col-span-2 flex flex-col gap-4">
          <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="font-semibold">
                  {playingRec
                    ? `Playback: ${playingRec.StartTime}`
                    : selectedCam
                    ? `Live: ${selectedCam.name}`
                    : 'Select a camera'}
                </span>
                {playingRec && (
                  <button
                    onClick={backToLive}
                    className="px-2.5 py-1 rounded bg-slate-100 hover:bg-slate-200 text-xs font-medium text-indigo-600"
                  >
                    Back to Live
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                {selectedCam && (
                  <button
                    onClick={toggleAnalytics}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium text-white ${
                      (playingRec ? playbackAnalyticsOn : analyticsOn)
                        ? 'bg-red-600 hover:bg-red-500'
                        : 'bg-emerald-600 hover:bg-emerald-500'
                    }`}
                  >
                    {(playingRec ? playbackAnalyticsOn : analyticsOn) ? (
                      <Square className="w-4 h-4" />
                    ) : (
                      <Play className="w-4 h-4" />
                    )}
                    {(playingRec ? playbackAnalyticsOn : analyticsOn) ? 'Stop Analytics' : 'Start Analytics'}
                  </button>
                )}
              </div>
            </div>
            <div className="aspect-video bg-black flex items-center justify-center relative">
              {selectedCam && player.url ? (
                player.mode === 'mediamtx' || player.mode === 'go2rtc' ? (
                  <>
                    {streamStatus === 'loading' && (
                      <div className="absolute inset-0 z-20 bg-black flex flex-col items-center justify-center gap-2 text-slate-500 text-sm pointer-events-none">
                        <Loader2 className="w-6 h-6 animate-spin text-indigo-400" />
                        <span>Loading live view...</span>
                      </div>
                    )}
                    <iframe
                      key={selectedCam.id}
                      src={player.url}
                      title={selectedCam.name}
                      onLoad={() => setTimeout(() => setStreamStatus('live'), 1200)}
                      className="relative z-10 w-full h-full border-0"
                      allow="autoplay; fullscreen"
                    />
                  </>
                ) : (
                  <>
                    {streamStatus === 'error' && (
                      <span className="text-red-400 text-sm">Camera offline or stream unavailable</span>
                    )}
                    <img
                      key={selectedCam.id}
                      src={player.url}
                      alt={selectedCam.name}
                      onError={() => setStreamStatus('error')}
                      className={`w-full h-full object-contain ${streamStatus === 'error' ? 'hidden' : ''}`}
                    />
                  </>
                )
              ) : (
                <span className="text-slate-500 text-sm">No camera selected</span>
              )}
            </div>
          </div>

          {/* Recordings */}
          <section className={`bg-white border border-slate-200 rounded-xl p-4 flex flex-col gap-3 ${showRecordings ? 'flex-1 min-h-0' : ''}`}>
            <div
              onClick={() => setShowRecordings((v) => !v)}
              className="flex items-center justify-between font-semibold cursor-pointer select-none"
            >
              <div className="flex items-center gap-2">
                <Calendar className="w-4 h-4 text-amber-600" />
                <span>Recordings</span>
              </div>
              {showRecordings ? (
                <ChevronDown className="w-4 h-4 text-slate-500" />
              ) : (
                <ChevronRight className="w-4 h-4 text-slate-500" />
              )}
            </div>

            {showRecordings && (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-end text-sm">
                  <div>
                    <label className="block text-slate-500 mb-1">From</label>
                    <input
                      type="datetime-local"
                      value={fromDate}
                      onChange={(e) => setFromDate(e.target.value)}
                      className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-500 mb-1">To</label>
                    <input
                      type="datetime-local"
                      value={toDate}
                      onChange={(e) => setToDate(e.target.value)}
                      className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2"
                    />
                  </div>
                  <button
                    onClick={fetchRecordings}
                    disabled={!selectedCam || loadingRec}
                    className="w-full bg-[#F5E6D3] hover:bg-[#EAD6BC] text-stone-900 border border-[#E2CEB0] disabled:opacity-50 py-2 rounded-lg font-medium"
                  >
                    {loadingRec ? 'Fetching...' : 'Fetch Recordings'}
                  </button>
                </div>

                <div className="flex-1 min-h-0 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {recError && <p className="text-xs text-red-400 col-span-full">{recError}</p>}
                  {!recError && recordings.length === 0 && (
                    <p className="text-xs text-slate-500 col-span-full">No recordings loaded.</p>
                  )}
                  {recordings.map((rec, i) => (
                    <button
                      key={i}
                      onClick={() => playRecording(rec)}
                      className="w-full text-left p-2.5 rounded-lg bg-slate-50 hover:bg-slate-100 border border-slate-200 text-xs transition"
                    >
                      <div className="font-medium text-stone-800">{rec.StartTime}</div>
                      <div className="text-slate-500">to {rec.EndTime}</div>
                    </button>
                  ))}
                </div>
              </>
            )}
          </section>
        </section>

        {/* Right col: Live Alerts & People Count + Recordings */}
        <div className="flex flex-col gap-4 h-[calc(100vh-3rem)]">
          {/* Live Alerts & People Count */}
          <section className="bg-white border border-slate-200 rounded-xl p-4 flex flex-col flex-1 min-h-0">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div className="flex items-center gap-2 font-semibold">
                  <Bell className="w-4 h-4 text-amber-600" />
                  <span>{playingRec ? 'Playback Alerts' : 'Live Alerts'}</span>
                  <span className="text-xs bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full">
                    {filteredEvents.length}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={alertFilter}
                    onChange={(e) => setAlertFilter(e.target.value)}
                    className="bg-slate-50 border border-slate-200 rounded-lg px-2 py-1 text-xs text-slate-800"
                  >
                    <option value="all">All Alerts</option>
                    <option value="missing_helmet">Missing Helmet</option>
                    <option value="missing_vest">Missing Vest</option>
                    <option value="missing_gloves">Missing Gloves</option>
                    <option value="missing_shoes">Missing Shoes</option>
                    <option value="all_missing">All PPE Missing</option>
                    <option value="ppe_ok">All PPE Present</option>
                  </select>
                  <div className="flex items-center gap-1.5 bg-slate-100 px-2.5 py-1 rounded-lg text-xs font-medium">
                    <Users className="w-3.5 h-3.5 text-emerald-600" />
                    <span>People: {events[0]?.people_count ?? 0}</span>
                  </div>
                </div>
              </div>
              <div className="space-y-1.5 overflow-y-auto flex-1 min-h-0">
                {filteredEvents.length === 0 ? (
                  <p className="text-xs text-slate-500">No matching alerts.</p>
                ) : (
                  filteredEvents.map((ev) => (
                    <div
                      key={ev.id}
                      className="flex items-center justify-between gap-2 px-3 py-2 rounded-lg bg-slate-50 border border-slate-200 text-xs"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {ev.snapshot_url && (
                          <button
                            type="button"
                            onClick={() => setPreviewEvent(ev)}
                            className="shrink-0"
                            title="View snapshot"
                          >
                            <img
                              src={ev.snapshot_url}
                              alt="alert"
                              className="w-12 h-8 object-cover rounded border border-slate-700 hover:border-indigo-400"
                            />
                          </button>
                        )}
                        <div className="truncate">
                          <span className="font-semibold text-amber-600">{ev.event_type}</span>
                          <span className="text-slate-700 ml-2">{ev.details}</span>
                        </div>
                      </div>
                      <span className="text-slate-500 shrink-0">{ev.created_at}</span>
                    </div>
                  ))
                )}
              </div>
            </section>
        </div>
      </main>

      {/* Snapshot Preview Modal */}
      {previewEvent && (
        <div
          onClick={() => setPreviewEvent(null)}
          className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="bg-white border border-slate-200 rounded-xl max-w-3xl w-full overflow-hidden"
          >
            <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-3 text-sm">
                <span className="font-semibold text-amber-600">{previewEvent.event_type}</span>
                <span className="text-slate-800">{previewEvent.details}</span>
                <span className="bg-slate-100 px-2 py-0.5 rounded text-xs text-emerald-600">
                  People: {previewEvent.people_count}
                </span>
              </div>
              <button
                onClick={() => setPreviewEvent(null)}
                className="text-slate-500 hover:text-slate-800 p-1 rounded hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="bg-black flex items-center justify-center max-h-[75vh]">
              <img
                src={previewEvent.snapshot_url}
                alt={previewEvent.details}
                className="max-h-[75vh] w-auto object-contain"
              />
            </div>
            <div className="px-4 py-2 text-xs text-slate-500 border-t border-slate-200">
              {previewEvent.created_at}
            </div>
          </div>
        </div>
      )}

      {/* Add NVR Modal */}
      {showAddNvr && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center p-4">
          <form
            onSubmit={handleAddNvr}
            className="bg-white border border-slate-200 rounded-xl p-6 w-full max-w-md space-y-4"
          >
            <h2 className="text-lg font-bold">Add Dahua NVR</h2>
            {nvrError && <div className="text-sm text-red-400">{nvrError}</div>}
            <input
              required
              placeholder="NVR Name (e.g. Main Gate)"
              value={nvrForm.name}
              onChange={(e) => setNvrForm({ ...nvrForm, name: e.target.value })}
              className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
            />
            <input
              required
              placeholder="NVR IP (e.g. 192.168.1.100)"
              value={nvrForm.ip}
              onChange={(e) => setNvrForm({ ...nvrForm, ip: e.target.value })}
              className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
            />
            <div className="grid grid-cols-2 gap-3">
              <input
                type="number"
                placeholder="HTTP Port"
                value={nvrForm.port}
                onChange={(e) => setNvrForm({ ...nvrForm, port: Number(e.target.value) })}
                className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
              />
              <input
                type="number"
                placeholder="RTSP Port"
                value={nvrForm.rtsp_port}
                onChange={(e) => setNvrForm({ ...nvrForm, rtsp_port: Number(e.target.value) })}
                className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <input
              required
              placeholder="Username"
              value={nvrForm.username}
              onChange={(e) => setNvrForm({ ...nvrForm, username: e.target.value })}
              className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
            />
            <input
              required
              type="password"
              placeholder="Password"
              value={nvrForm.password}
              onChange={(e) => setNvrForm({ ...nvrForm, password: e.target.value })}
              className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddNvr(false)}
                className="px-4 py-2 rounded-lg text-sm bg-slate-100 hover:bg-slate-200"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={loadingNvr}
                className="px-4 py-2 rounded-lg text-sm bg-[#F5E6D3] hover:bg-[#EAD6BC] text-stone-900 border border-[#E2CEB0] font-medium"
              >
                {loadingNvr ? 'Connecting...' : 'Connect & Fetch Cameras'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
