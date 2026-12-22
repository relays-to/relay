import mermaid from "mermaid"

const darkScheme = matchMedia("(prefers-color-scheme: dark)")

function isDark() {
  return darkScheme.matches
}

function readStyleVariable(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

// Mermaid parses theme colors with d3-color, which cannot read
// oklch(), color-mix(), or light-dark(). Normalize every value:
// a style probe resolves var() and light-dark(), then one painted
// pixel reads the concrete sRGB values back through getImageData().
const probe = document.createElement("span")
const canvas = document.createElement("canvas")
canvas.width = canvas.height = 1
const context = canvas.getContext("2d", { willReadFrequently: true })

function resolve(cssColor) {
  probe.style.color = cssColor
  document.body.appendChild(probe)
  const computed = getComputedStyle(probe).color
  probe.remove()
  context.clearRect(0, 0, 1, 1)
  context.fillStyle = "transparent"
  context.fillStyle = computed
  context.fillRect(0, 0, 1, 1)
  const [red, green, blue, alpha] = context.getImageData(0, 0, 1, 1).data
  if (alpha === 255) return `rgb(${red} ${green} ${blue})`
  return `rgb(${red} ${green} ${blue} / ${alpha / 255})`
}

function createThemeVariables() {
  const dark = isDark()
  const primary = readStyleVariable(dark ? "--color-primary-text" : "--color-primary")
  const background = resolve(dark ? "oklch(0.145 0 0)" : "white")
  const fill = resolve(
    `color-mix(in srgb, ${primary} ${dark ? 24 : 8}%, ${background})`,
  )
  const border = resolve(
    `color-mix(in srgb, ${primary} 55%, ${readStyleVariable("--color-border")})`,
  )
  const foreground = resolve(readStyleVariable("--color-foreground"))
  const muted = resolve(readStyleVariable("--color-muted"))
  const mutedBorder = resolve(readStyleVariable("--color-border"))
  const mutedForeground = resolve(readStyleVariable("--color-muted-foreground"))
  return {
    background: "transparent",
    fontSize: "15px",
    fontFamily: getComputedStyle(document.body).fontFamily,
    textColor: foreground,
    titleColor: foreground,
    primaryColor: fill,
    primaryTextColor: foreground,
    primaryBorderColor: border,
    mainBkg: fill,
    nodeBorder: border,
    lineColor: resolve(`color-mix(in srgb, ${primary} 40%, ${mutedForeground})`),
    edgeLabelBackground: background,
    secondaryColor: muted,
    secondaryTextColor: foreground,
    secondaryBorderColor: mutedBorder,
    tertiaryColor: resolve(readStyleVariable("--color-secondary")),
    tertiaryTextColor: foreground,
    clusterBkg: resolve(`color-mix(in srgb, ${primary} 5%, ${background})`),
    clusterBorder: resolve(`color-mix(in srgb, ${primary} 25%, ${mutedBorder})`),
    actorBkg: fill,
    actorBorder: border,
    actorTextColor: foreground,
    signalTextColor: foreground,
    labelBoxBkgColor: muted,
    labelBoxBorderColor: mutedBorder,
    labelTextColor: mutedForeground,
    loopTextColor: mutedForeground,
    altBackground: muted,
    noteBkgColor: muted,
    noteTextColor: foreground,
    noteBorderColor: mutedBorder,
    doneTaskBkgColor: resolve(readStyleVariable("--color-chart-green")),
    doneTaskBorderColor: resolve(readStyleVariable("--color-chart-green")),
    activeTaskBkgColor: resolve(readStyleVariable("--color-chart-yellow")),
    activeTaskBorderColor: resolve(readStyleVariable("--color-chart-yellow")),
    critBkgColor: resolve(readStyleVariable("--color-chart-red")),
    critBorderColor: resolve(readStyleVariable("--color-chart-red")),
    taskBkgColor: resolve(readStyleVariable("--color-chart-gray")),
    taskBorderColor: resolve(readStyleVariable("--color-chart-gray")),
    gridColor: mutedBorder,
    todayLineColor: mutedBorder,
  }
}

async function render() {
  const nodes = [...document.querySelectorAll("pre.mermaid")]
  if (!nodes.length) return
  for (const node of nodes) {
    node.dataset.mermaidSource ??= node.textContent
    node.removeAttribute("data-processed")
    node.textContent = node.dataset.mermaidSource
  }
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    theme: "base",
    themeVariables: createThemeVariables(),
    flowchart: { curve: "basis", padding: 14 },
    sequence: { useMaxWidth: true, diagramMarginX: 16, diagramMarginY: 12 },
    gantt: { useMaxWidth: true },
  })
  try {
    await mermaid.run({ nodes })
  } catch (error) {
    console.error("mermaid", error)
  }
}

render()
darkScheme.addEventListener("change", render)
