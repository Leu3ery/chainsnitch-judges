import '@fontsource-variable/inter/index.css'
import '@xyflow/react/dist/style.css'
import './style.css'

export const metadata = { title: 'ChainSnitch', description: 'Trace transactions and inspect the evidence.' }
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  )
}
