import { useEffect, useRef } from 'react'
import cytoscape from 'cytoscape'

// Plain results graph (not SIERRA -- that is a later phase).
// Nodes are entities, deduplicated by entity_id on the backend.
// Edges are labelled by relationship_type, plus ownership % if present.
export default function GraphView({ graph, onSelect }) {
  const containerRef = useRef(null)

  useEffect(() => {
    if (!containerRef.current || !graph?.nodes?.length) return undefined

    const elements = [
      ...graph.nodes.map((node) => ({
        data: {
          id: node.id,
          label: node.properties?.name || node.id,
          properties: node.properties || {},
          kind: 'node',
        },
      })),
      ...graph.edges.map((edge) => {
        const props = edge.properties || {}
        const pct =
          props.min_share_ownership != null
            ? ` ${props.min_share_ownership}-${props.max_share_ownership ?? ''}%`
            : ''
        return {
          data: {
            id: edge.id,
            source: edge.source,
            target: edge.target,
            label: `${props.relationship_type || edge.type}${pct}`,
            properties: props,
            kind: 'edge',
          },
        }
      }),
    ]

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      layout: { name: 'cose', animate: false, padding: 30 },
      style: [
        {
          selector: 'node',
          style: {
            'background-color': '#2563eb',
            label: 'data(label)',
            color: '#111827',
            'font-size': 11,
            'text-wrap': 'wrap',
            'text-max-width': 140,
            'text-valign': 'bottom',
            'text-margin-y': 6,
            width: 34,
            height: 34,
          },
        },
        {
          selector: 'edge',
          style: {
            width: 2,
            'line-color': '#94a3b8',
            'target-arrow-color': '#94a3b8',
            'target-arrow-shape': 'triangle',
            'curve-style': 'bezier',
            label: 'data(label)',
            'font-size': 10,
            color: '#475569',
            'text-background-color': '#ffffff',
            'text-background-opacity': 0.85,
            'text-background-padding': 2,
          },
        },
        {
          selector: ':selected',
          style: { 'background-color': '#f59e0b', 'line-color': '#f59e0b' },
        },
      ],
    })

    cy.on('tap', 'node, edge', (event) => {
      const data = event.target.data()
      onSelect?.({
        kind: data.kind,
        title: data.label,
        id: data.id,
        properties: data.properties || {},
      })
    })

    return () => cy.destroy()
  }, [graph, onSelect])

  if (!graph?.nodes?.length) {
    return (
      <div className="empty-state">
        No graph to draw for these results — they contain no nodes or
        relationships. See the table view instead.
      </div>
    )
  }

  return <div ref={containerRef} className="graph-canvas" />
}
