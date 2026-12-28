import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dateTime, type Check } from './api'

export default function LatencyChart({ samples }: { samples: Check[] }) {
  const points = [...samples].reverse().map((check) => ({ time: dateTime(check.checkedAt), ms: check.latencyMs }))
  return <div className="chart">
    <ResponsiveContainer width="100%" height={235}>
      <LineChart data={points}>
        <CartesianGrid vertical={false} stroke="#e1e8e4" />
        <XAxis dataKey="time" hide />
        <YAxis unit=" ms" width={65} />
        <Tooltip />
        <Line dataKey="ms" name="Latency (ms)" type="monotone" stroke="#26735d" strokeWidth={2} dot />
      </LineChart>
    </ResponsiveContainer>
  </div>
}
