import type { StylesheetJson } from 'cytoscape'

/** Shared visual grammar for document facts and code relationships. */
export function graphCanvasStyles(dark = false): StylesheetJson {
  const foreground = dark ? '#e1efe8' : '#30463c'
  const surface = dark ? '#14251f' : '#ffffff'
  return [
    { selector: 'node', style: {
      width: 'data(nodeSize)', height: 'data(nodeSize)',
      'background-color': 'data(color)', 'background-opacity': 0.95,
      'border-color': surface, 'border-width': 3,
      label: 'data(label)', 'font-size': 11, 'font-weight': 500, color: foreground,
      'text-wrap': 'ellipsis', 'text-max-width': '130px', 'text-valign': 'bottom',
      'text-halign': 'center', 'text-margin-y': 10,
      'text-background-color': surface, 'text-background-opacity': 0.86,
      'text-background-padding': '3px', 'overlay-opacity': 0,
      'underlay-color': '#0bb779', 'underlay-padding': 8, 'underlay-opacity': 0,
    } },
    { selector: 'node[seed = 1]', style: { 'border-color': '#18aa78', 'border-width': 3, 'underlay-opacity': 0.12 } },
    { selector: 'node:selected', style: { 'border-color': '#0b9564', 'border-width': 3, 'underlay-opacity': 0.18, 'font-weight': 700 } },
    { selector: 'edge', style: {
      width: 'mapData(confidence, 0, 1, 1, 2)', 'line-color': 'data(edgeColor)',
      'target-arrow-color': 'data(edgeColor)', opacity: dark ? 0.55 : 0.42,
      'target-arrow-shape': 'triangle', 'arrow-scale': 0.8, 'curve-style': 'bezier',
      'control-point-step-size': 40, label: 'data(displayLabel)', 'font-size': 9,
      color: dark ? '#b1c6bb' : '#74867c', 'text-background-color': surface,
      'text-background-opacity': 0.95, 'text-background-padding': '3px',
      'text-rotation': 'autorotate', 'overlay-opacity': 0,
    } },
    { selector: 'edge[confidence < 0.7]', style: { 'line-style': 'dashed', opacity: 0.35 } },
    { selector: 'edge[manual = 1]', style: { 'line-color': '#a27ad0', 'target-arrow-color': '#a27ad0', 'line-style': 'solid' } },
    { selector: 'edge:selected, edge.hovered', style: {
      'line-color': '#10a975', 'target-arrow-color': '#10a975', opacity: 1,
      width: 3, label: 'data(label)', 'z-index': 10,
    } },
    { selector: '.faded', style: { opacity: 0.14, 'text-opacity': 0.12 } },
    { selector: '.focused', style: { 'z-index': 5, opacity: 1 } },
  ]
}

const colors = ['#28b187', '#4f8eef', '#ec954a', '#a582d6', '#dd7ca5', '#3bb7bd', '#7698ce', '#a1b765']
export function graphTypeColor(type: string): string {
  let hash = 0
  for (const char of type) hash = ((hash << 5) - hash + char.charCodeAt(0)) | 0
  return colors[Math.abs(hash) % colors.length]
}
