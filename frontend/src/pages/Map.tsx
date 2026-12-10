import { useQuery } from '@tanstack/react-query'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { MapPin } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import PhotoGrid from '../components/PhotoGrid'
import { Button, Empty, PageHeader } from '../components/ui'
import { api, qs } from '../lib/api'

type Bounds = [number, number, number, number]
type Point = { lat: number; lon: number; count: number; bounds: Bounds }
const WORLD: Bounds = [-90, -180, 90.000001, 180.000001]
const limit = (n: number, min: number, max: number) => Math.max(min, Math.min(max, n))

export default function MapPage() {
  const host = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const markers = useRef<L.LayerGroup | null>(null)
  const [viewport, setViewport] = useState({ bounds: WORLD, cell: 20 })
  const [selected, setSelected] = useState<Point | null>(null)
  const [mapError, setMapError] = useState(false)
  const result = useQuery({
    queryKey: ['map-points', viewport],
    queryFn: () => api.get<{ points: Point[] }>(`/api/discovery/map${qs({ bounds: viewport.bounds, cell: viewport.cell })}`),
    placeholderData: previous => previous,
  })

  useEffect(() => {
    if (!host.current) return
    const controller = new AbortController()
    const instance = L.map(host.current, {
      crs: L.CRS.EPSG4326,
      maxBounds: [[-90, -180], [90, 180]],
      maxBoundsViscosity: 1,
      minZoom: -2, maxZoom: 14, zoomSnap: 0.25, scrollWheelZoom: false, attributionControl: false,
    }).fitWorld({ padding: [8, 8], animate: false })
    map.current = instance
    markers.current = L.layerGroup().addTo(instance)
    const update = () => {
      const box = instance.getBounds()
      const bounds: Bounds = [
        limit(box.getSouth(), WORLD[0], WORLD[2]), limit(box.getWest(), WORLD[1], WORLD[3]),
        limit(box.getNorth(), WORLD[0], WORLD[2]), limit(box.getEast(), WORLD[1], WORLD[3]),
      ]
      setViewport({ bounds, cell: (box.getEast() - box.getWest()) / Math.max(1, host.current!.clientWidth) * 58 })
    }
    instance.on('moveend resize', update)
    update()
    const resize = new ResizeObserver(() => instance.invalidateSize())
    resize.observe(host.current)
    void fetch('/maps/world.json', { signal: controller.signal }).then(r => {
      if (!r.ok) throw new Error('Map outline unavailable')
      return r.json()
    }).then(data => {
      L.geoJSON(data, { interactive: false, style: { className: 'offline-land', weight: 1 } }).addTo(instance)
    }).catch(() => {
      if (!controller.signal.aborted) setMapError(true)
    })
    return () => { controller.abort(); resize.disconnect(); instance.remove(); markers.current = null; map.current = null }
  }, [])

  useEffect(() => {
    const layer = markers.current
    if (!layer) return
    layer.clearLayers()
    for (const point of result.data?.points ?? []) {
      const active = !!selected && point.bounds.every((edge, i) => edge === selected.bounds[i])
      const icon = L.divIcon({
        className: active ? 'map-pin map-pin-active' : 'map-pin',
        html: String(point.count),
        iconSize: [38, 38],
      })
      const label = `${point.count} ${point.count === 1 ? 'photo' : 'photos'} near ${point.lat.toFixed(2)}°, ${point.lon.toFixed(2)}°`
      const marker = L.marker([point.lat, point.lon], { icon, title: label, keyboard: true })
        .on('click', () => setSelected(point)).addTo(layer)
      marker.getElement()?.setAttribute('aria-label', label)
    }
  }, [result.data, selected])

  const header = (
    <div>
      <PageHeader title="Map" subtitle="Browse photos by the GPS location saved by your camera." />
      <div className="px-4 md:px-8 pb-4">
        <div className="relative isolate overflow-hidden rounded-2xl border border-line">
          <div ref={host} className="offline-map h-[45dvh] min-h-[250px] max-h-[560px]" aria-label="Offline photo map" />
          <button className="absolute z-[500] top-2.5 right-2.5 h-8 px-3 rounded-full bg-bg text-fg border border-line text-xs font-medium"
            onClick={() => { map.current?.fitWorld({ padding: [8, 8], animate: false }); setSelected(null) }}>World view</button>
        </div>
        <div className="mt-2 flex flex-wrap justify-between gap-x-4 gap-y-1 text-xs text-muted">
          <span role="status">{result.isPending ? 'Finding geotagged photos…' : result.error ? result.error.message : mapError ? 'Map outline unavailable' : result.data?.points.length ? 'Select a pin to see its photos.' : 'No geotagged photos in this view.'}</span>
          <span>Offline map · Natural Earth</span>
        </div>
        {selected && <div className="mt-5 flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Photos near {selected.lat.toFixed(2)}°, {selected.lon.toFixed(2)}°</h2>
          <Button size="sm" variant="ghost" onClick={() => setSelected(null)}>Clear pin</Button>
        </div>}
      </div>
    </div>
  )

  return <>
    {header}
    {selected && <PhotoGrid key={selected.bounds.join(',')} params={{ kind: 'image', geo: selected.bounds }}
      empty={<Empty icon={<MapPin size={36} />} title="No matching photos" />} />}
  </>
}
