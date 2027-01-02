.pragma library

function formatBytes(bytes) {
    const n = Number(bytes || 0)
    if (!isFinite(n) || n <= 0) return "0 B"
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB"
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB"
    if (n >= 1024) return (n / 1024).toFixed(0) + " KB"
    return Math.round(n) + " B"
}

function toJsArray(v) {
    if (!v) return []
    if (Array.isArray(v)) return v
    const len = Number(v.length || 0)
    const out = []
    for (let i = 0; i < len; ++i)
        out.push(v[i])
    return out
}
