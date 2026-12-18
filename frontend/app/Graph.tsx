import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Graph as Layout, layout } from '@dagrejs/dagre'
import {
  ReactFlow,
  Handle,
  Position,
  MarkerType,
  BaseEdge,
  EdgeLabelRenderer,
  Controls,
  ControlButton,
  MiniMap,
  Background,
  type Node,
  type Edge,
  type XYPosition,
  type NodeProps,
  type EdgeProps,
  type ReactFlowInstance,
} from '@xyflow/react'
import {
  Flag,
  Maximize,
  ScanFace,
  Wallet,
  Landmark,
  Waypoints,
  Shuffle,
  HelpCircle,
  Pin,
  ArrowRightLeft,
} from 'lucide-react'
import type { GraphNode, GraphEdge } from '../contract/types'
import { human, short, chainName } from './state'

type Address = Node<{ item: GraphNode; vertical: boolean }, 'address'>
type Route = { points: XYPosition[]; label: XYPosition; reversed: boolean }
type Transfer = Edge<
  { item: GraphEdge; vertical: boolean; offset: number; route?: Route; open: () => void },
  'transfer'
>
const roles = {
  seed: Flag,
  suspect: ScanFace,
  hop: Wallet,
  exchange: Landmark,
  bridge: Waypoints,
  mixer: Shuffle,
  unknown: HelpCircle,
}
const colors = { fact: '#16ad80', hypothesis: '#e49019', unverified: '#9399a4', swap: '#895ee2' }
function tone(edge: GraphEdge) {
  return !edge.ev_ids.length ? 'unverified' : edge.target_chain ? 'swap' : edge.kind
}

function AddressNode({ data: { item: n, vertical } }: NodeProps<Address>) {
  const Icon = roles[n.role]
  return (
    <div
      className={'address ' + n.role + ' ' + n.status}
      title={[n.address, n.note, n.label_source].filter(Boolean).join('\n')}
    >
      <Handle id="in" type="target" position={vertical ? Position.Top : Position.Left} />
      <div className="row">
        <i className="symbol">
          <Icon />
        </i>
        <strong>{human(n.role)}</strong>
        {n.pinned && <Pin size={14} />}
        <small className="push">{chainName(n.chain)}</small>
      </div>
      <div className="address-name">
        {n.label && <strong>{n.label}</strong>}
        <code>{short(n.address)}</code>
      </div>
      {!!n.label_tags?.length && (
        <div className="tags">
          {n.label_tags.map((tag) => (
            <span key={tag} className={/sanction|ofac/i.test(tag) ? 'danger' : ''}>
              {tag}
            </span>
          ))}
        </div>
      )}
      <Handle
        id="return-in"
        type="target"
        className="return-handle"
        position={vertical ? Position.Bottom : Position.Right}
      />
      <Handle
        id="return-out"
        type="source"
        className="return-handle"
        position={vertical ? Position.Top : Position.Left}
      />
      <Handle id="out" type="source" position={vertical ? Position.Bottom : Position.Right} />
    </div>
  )
}
function TransferEdge(props: EdgeProps<Transfer>) {
  const { sourceX: x, sourceY: y, targetX: u, targetY: v, markerEnd, data } = props
  if (!data) return null
  const { item: e, vertical, offset, route, open } = data
  const backward = vertical ? v <= y : u <= x
  const bend = offset + (backward ? -155 : 0)
  const dx = vertical ? bend : 0,
    dy = vertical ? 0 : bend
  const w = vertical ? 0 : Math.max((u - x) * 0.42, 65),
    h = vertical ? Math.max((v - y) * 0.42, 52) : 0
  const path = route
    ? ['M ' + x + ' ' + y, ...route.points.map((p) => 'L ' + p.x + ' ' + p.y), 'L ' + u + ' ' + v].join(' ')
    : 'M ' + x + ' ' + y + ' C ' + [x + w + dx, y + h + dy, u - w + dx, v - h + dy, u, v].join(' ')
  const left = route?.label.x ?? (x + u) / 2 + 0.75 * dx,
    top = route?.label.y ?? (y + v) / 2 + 0.75 * dy
  const color = colors[tone(e)]
  const info = [e.timestamp, e.tx_hash, e.target_tx_hash, e.note].filter(Boolean).join('\n')
  return (
    <>
      <g>
        <title>{info}</title>
        <BaseEdge
          path={path}
          markerEnd={markerEnd}
          style={{
            stroke: color,
            strokeWidth: 1.9,
            strokeDasharray: e.kind === 'hypothesis' ? '6 5' : undefined,
          }}
        />
      </g>
      <EdgeLabelRenderer>
        <div className="flow-label" style={{ left, top }}>
          <button className="nodrag nopan" onClick={open} title={info} style={{ borderColor: color + '65' }}>
            {e.target_chain && <ArrowRightLeft size={13} />}
            {e.ev_ids.length ? e.amount || e.ev_ids.join(', ') : 'Unverified'}
          </button>
          {e.reason && (
            <small style={{ color: tone(e) === 'hypothesis' ? '#925900' : undefined }}>
              {human(e.reason)}
            </small>
          )}
        </div>
      </EdgeLabelRenderer>
    </>
  )
}
const nodeTypes = { address: AddressNode },
  edgeTypes = { transfer: TransferEdge }
const fit = { padding: { x: '5%', y: '12%' }, maxZoom: 1.2 } as const
type Props = {
  nodes: GraphNode[]
  edges: GraphEdge[]
  onNode: (node: GraphNode) => void
  onEdge: (edge: GraphEdge) => void
  waiting: boolean
}

export default function Graph({ nodes, edges, onNode, onEdge, waiting }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const [vertical, setVertical] = useState(() => window.innerWidth < 740)
  const [flow, setFlow] = useState<ReactFlowInstance<Address, Transfer>>()
  const [overrides, setOverrides] = useState<Record<string, Partial<Pick<Address, 'position' | 'measured'>>>>(
    {},
  )
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      setVertical(entry.contentRect.width < 740)
      setSize({ width: entry.contentRect.width, height: entry.contentRect.height })
    })
    observer.observe(box.current!)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    setOverrides((old) =>
      Object.fromEntries(Object.entries(old).map(([id, { measured }]) => [id, { measured }])),
    )
  }, [vertical])
  const arranged = useMemo(() => {
    const pairs = new Map<string, number>()
    for (const edge of edges) {
      const key = [edge.from, edge.to].sort().join('>')
      pairs.set(key, (pairs.get(key) || 0) + 1)
    }
    const dense = [...pairs.values()].some((count) => count > 2)
    const graph = new Layout({ multigraph: dense }).setGraph({
      rankdir: vertical ? 'TB' : 'LR',
      ranksep: dense ? 80 : vertical ? 128 : 172,
      edgesep: 18,
      nodesep: 92,
    })
    for (const n of nodes) graph.setNode(n.id, { width: 212, height: 124 })
    for (const e of edges) {
      if (dense) graph.setEdge(e.from, e.to, { width: 154, height: 64, labelpos: 'c' }, e.id)
      else graph.setEdge(e.from, e.to, {})
    }
    layout(graph)
    const routes = new Map<string, Route>()
    if (dense) {
      for (const edge of edges) {
        const { points, x, y } = graph.edge(edge.from, edge.to, edge.id)
        const axis = vertical ? 'y' : 'x'
        routes.set(edge.id, {
          points: points.slice(1, -1),
          label: { x, y },
          reversed: graph.node(edge.from)[axis] > graph.node(edge.to)[axis],
        })
      }
    }
    const addresses = nodes.map((item): Address => {
      const { x, y } = graph.node(item.id)
      return {
        id: item.id,
        type: 'address',
        sourcePosition: vertical ? Position.Bottom : Position.Right,
        targetPosition: vertical ? Position.Top : Position.Left,
        position: { x, y },
        data: { item, vertical },
        ariaLabel: item.label || item.address,
      }
    })
    const { width, height } = graph.graph()
    return { addresses, routes, bounds: dense ? { x: 0, y: 0, width, height } : undefined }
  }, [nodes, edges, vertical])
  const links = useMemo(() => {
    const groups = new Map<string, GraphEdge[]>()
    for (const e of edges) {
      const key = e.from + '>' + e.to
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key)!.push(e)
    }
    return edges.map((item): Transfer => {
      const group = groups.get(item.from + '>' + item.to)!
      const offset = (group.indexOf(item) - (group.length - 1) / 2) * (vertical ? 206 : 140)
      const route = arranged.routes.get(item.id)
      return {
        id: item.id,
        type: 'transfer',
        sourceHandle: route?.reversed ? 'return-out' : 'out',
        targetHandle: route?.reversed ? 'return-in' : 'in',
        source: item.from,
        target: item.to,
        ariaLabel: item.amount || 'Unverified',
        markerEnd: { type: MarkerType.ArrowClosed, color: colors[tone(item)], width: 16, height: 16 },
        data: { item, offset, vertical, route, open: () => onEdge(item) },
      }
    })
  }, [edges, arranged, vertical, onEdge])
  const fitGraph = useCallback(() => {
    if (!flow || !nodes.length) return
    if (arranged.bounds) {
      const b = flow.getNodesBounds(nodes.map((n) => n.id))
      const x = Math.min(0, b.x),
        y = Math.min(0, b.y)
      flow.fitBounds(
        {
          x,
          y,
          width: Math.max(arranged.bounds.width, b.x + b.width) - x,
          height: Math.max(arranged.bounds.height, b.y + b.height) - y,
        },
        { padding: 0.12 },
      )
    } else flow.fitView(fit)
  }, [flow, arranged, nodes])
  useEffect(() => {
    fitGraph()
  }, [fitGraph, size])
  return (
    <div className="graph" ref={box}>
      <ReactFlow<Address, Transfer>
        key={vertical ? 'vertical' : 'horizontal'}
        nodes={arranged.addresses.map((node) => ({ ...node, ...overrides[node.id] }))}
        edges={links}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        nodeOrigin={[0.5, 0.5]}
        onInit={setFlow}
        fitView={!arranged.bounds}
        fitViewOptions={fit}
        minZoom={0.06}
        maxZoom={2.5}
        onNodesChange={(changes) => {
          // Keep the measurements React Flow needs to reveal nodes and route edges.
          const updates = [...changes.getByType('position'), ...changes.getByType('dimensions')]
          if (!updates.length) return
          setOverrides((old) => {
            const next = { ...old }
            for (const change of updates) {
              if (change.type === 'position' && change.position)
                next[change.id] = { ...next[change.id], position: change.position }
              if (change.type === 'dimensions' && change.dimensions)
                next[change.id] = { ...next[change.id], measured: change.dimensions }
            }
            return next
          })
        }}
        onNodeClick={(_, n) => onNode(n.data.item)}
        onNodeContextMenu={(ev, n) => {
          ev.preventDefault()
          onNode(n.data.item)
        }}
        onEdgeClick={(_, e) => e.data?.open()}
        nodesConnectable={false}
        deleteKeyCode={null}
      >
        <Background gap={12} size={0.85} color="#cdd4de" />
        <Controls showFitView={!arranged.bounds} showInteractive={false} fitViewOptions={fit}>
          {arranged.bounds && (
            <ControlButton title="Fit View" aria-label="Fit View" onClick={fitGraph}>
              <Maximize />
            </ControlButton>
          )}
        </Controls>
        {nodes.length > 5 && (
          <MiniMap<Address>
            pannable
            zoomable
            nodeColor={(n) => (n.data.item.role === 'seed' ? '#347bff' : '#8c98ab')}
          />
        )}
      </ReactFlow>
      <div className="legend">
        {(['fact', 'hypothesis', 'unverified', 'swap'] as const).map(
          (key) =>
            (key === 'fact' || key === 'hypothesis' || edges.some((e) => tone(e) === key)) && (
              <span key={key}>
                <i
                  style={{
                    borderColor: colors[key],
                    borderTopStyle: key === 'hypothesis' ? 'dashed' : 'solid',
                  }}
                />
                {key === 'swap' ? 'Cross-chain' : human(key)}
              </span>
            ),
        )}
      </div>
      {!nodes.length && (
        <p className="graph-empty">{waiting ? 'Waiting for the first transfer…' : 'No transfers mapped'}</p>
      )}
    </div>
  )
}
