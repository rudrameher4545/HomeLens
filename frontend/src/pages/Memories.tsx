import { CalendarClock } from 'lucide-react'
import { useState } from 'react'
import PhotoGrid from '../components/PhotoGrid'
import { Empty, PageHeader } from '../components/ui'

export default function MemoriesPage() {
  const [today] = useState(() => new Date())
  const day = [today.getMonth() + 1, today.getDate()].map(value => String(value).padStart(2, '0')).join('-')
  const label = today.toLocaleDateString(undefined, { month: 'long', day: 'numeric' })

  return <PhotoGrid params={{ kind: 'image', memory_day: day }}
    header={<PageHeader title="On this day" subtitle={`Photos taken on ${label} in previous years.`} />}
    empty={<Empty icon={<CalendarClock size={40} />} title="No memories for this date">
      Photos with an original capture date will appear here on their anniversary.
    </Empty>} />
}
