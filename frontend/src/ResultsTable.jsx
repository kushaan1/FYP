function formatCell(value) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  if (Array.isArray(value)) return value.map(formatCell).join(', ')
  if (typeof value === 'object') {
    if (value._kind === 'node') {
      const props = value.properties || {}
      return props.name ? `${props.name} (${props.entity_id || ''})` : JSON.stringify(props)
    }
    if (value._kind === 'relationship') {
      const props = value.properties || {}
      return props.relationship_type || value.type || JSON.stringify(props)
    }
    if (value._kind === 'path') {
      return (value.nodes || [])
        .map((node) => node.properties?.name || node.properties?.entity_id || '?')
        .join(' → ')
    }
    return JSON.stringify(value)
  }
  return String(value)
}

export default function ResultsTable({ results }) {
  const columns = results?.columns || []
  const rows = results?.rows || []

  if (!rows.length) {
    return (
      <div className="empty-state">
        No rows returned. Ownership percentages are present on only 92 of
        7,498 source rows and dates are often missing, so a filtered query
        can legitimately come back empty.
      </div>
    )
  }

  // Single scalar result, e.g. a count: show it as a stat, not a table.
  if (rows.length === 1 && columns.length === 1) {
    return (
      <div className="stat-result">
        <div className="stat-value">{formatCell(rows[0][columns[0]])}</div>
        <div className="stat-label">{columns[0]}</div>
      </div>
    )
  }

  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {columns.map((column) => (
                <td key={column}>{formatCell(row[column])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
