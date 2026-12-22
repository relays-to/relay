import { LitElement, html } from "lit"

const cache = new Map()
const LOOKUP_ENDPOINT = "https://ipwho.is/"
const REQUEST_TIMEOUT_MS = 8000

/** Show the network behind an address, with an optional map. */
export class NetworkLocation extends LitElement {
  static properties = {
    address: { type: String },
    map: { type: Boolean },
    hideAddress: { type: Boolean, attribute: "hide-address" },
    details: { state: true },
    error: { state: true },
    loading: { state: true },
    mapReady: { state: true },
  }

  constructor() {
    super()
    this.address = ""
    this.map = false
    this.hideAddress = false
    this.details = null
    this.error = false
    this.loading = false
    this.mapReady = false
    this.visible = false
    this.pendingAddress = ""
  }

  createRenderRoot() {
    return this
  }

  connectedCallback() {
    super.connectedCallback()
    // Dialogs keep their content out of view until opened, so the lookup
    // waits for the first paint instead of running for every message.
    this.intersectionObserver = new IntersectionObserver(async (entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        this.intersectionObserver.disconnect()
        this.visible = true
        if (this.map) {
          try {
            await import("#js/location-map.js")
            this.mapReady = true
          } catch {
            this.map = false
          }
        }
        this.fetchDetails()
      }
    })
    this.intersectionObserver.observe(this)
  }

  disconnectedCallback() {
    this.intersectionObserver?.disconnect()
    super.disconnectedCallback()
  }

  updated(changedProperties) {
    if (changedProperties.has("address") && this.visible) {
      this.fetchDetails()
    }
  }

  get labels() {
    const dataset = document.getElementById("transmission-profile")?.dataset ?? {}
    return {
      unavailable: this.dataset.unavailable || dataset.unavailable,
      retry: this.dataset.retry || dataset.retry,
      map: this.dataset.map || dataset.map,
    }
  }

  async fetchDetails() {
    const address = this.address
    if (!address || this.pendingAddress === address) {
      return
    }
    if (cache.has(address)) {
      this.details = cache.get(address)
      this.error = false
      this.loading = false
      return
    }
    this.pendingAddress = address
    this.loading = true
    this.error = false
    try {
      const response = await fetch(`${LOOKUP_ENDPOINT}${encodeURIComponent(address)}`, {
        referrerPolicy: "no-referrer",
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      })
      const result = await response.json()
      if (!result.success) {
        throw new Error(result.message || "lookup failed")
      }
      cache.set(address, result)
      if (this.address === address) {
        this.details = result
      }
    } catch {
      if (this.address === address) {
        this.error = true
      }
    } finally {
      if (this.address === address) {
        this.loading = false
        this.pendingAddress = ""
      }
    }
  }

  get location() {
    return [this.details?.city, this.details?.region, this.details?.country]
      .filter(Boolean)
      .join(", ")
  }

  get network() {
    return this.details?.connection?.org || this.details?.connection?.isp
  }

  renderMap() {
    const { latitude, longitude } = this.details
    const label = `${this.labels.map || "Map"}: ${this.address}`
    return html`
      <location-map
        class="block aspect-[3/2] w-full border-b border-border"
        data-latitude=${latitude}
        data-longitude=${longitude}
        aria-label=${label}
      ></location-map>
    `
  }

  renderSkeleton() {
    if (!this.map) {
      return html`
        <div class="flex flex-col gap-1.5">
          ${
            this.hideAddress
              ? ""
              : html`<code class="text-sm font-medium">${this.address}</code>`
          }
          <div class="skeleton h-5 w-40"></div>
        </div>
      `
    }
    return html`
      <div class="card gap-0 overflow-hidden p-0" data-size="sm">
        <div class="skeleton aspect-[3/2] w-full rounded-none"></div>
        <header class="p-4">
          <h3><code>${this.address}</code></h3>
          <div class="skeleton h-3 w-40"></div>
        </header>
      </div>
    `
  }

  renderUnavailable() {
    return html`
      <div
        class="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-muted-foreground"
      >
        ${
          this.hideAddress ? "" : html`<code class="font-medium">${this.address}</code>`
        }
        <span>${this.labels.unavailable || "Location unavailable."}</span>
        <span aria-hidden="true">·</span>
        <button
          type="button"
          class="btn"
          data-variant="link"
          data-size="xs"
          @click=${() => this.fetchDetails()}
        >
          ${this.labels.retry || "Retry"}
        </button>
      </div>
    `
  }

  renderSummary() {
    return html`
      <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
        ${
          this.hideAddress
            ? ""
            : html`<code class="text-sm font-medium">${this.address}</code>`
        }
        ${
          this.network
            ? html`<span class="badge" data-variant="secondary">${this.network}</span>`
            : ""
        }
        ${
          this.location
            ? html`<span class="text-sm text-muted-foreground">${this.location}</span>`
            : ""
        }
      </div>
    `
  }

  renderCard() {
    const hasMap =
      typeof this.details.latitude === "number" &&
      typeof this.details.longitude === "number"
    return html`
      <div class="card gap-0 overflow-hidden ${hasMap ? "p-0" : ""}" data-size="sm">
        ${
          hasMap
            ? this.mapReady
              ? this.renderMap()
              : html`<div class="skeleton aspect-[3/2] w-full rounded-none"></div>`
            : ""
        }
        <header class="${hasMap ? "p-4" : ""}">
          ${this.hideAddress ? "" : html`<h3><code>${this.address}</code></h3>`}
          ${this.location ? html`<p>${this.location}</p>` : ""}
          ${
            this.network
              ? html`<div class="card-action">
                  <span class="badge" data-variant="secondary">${this.network}</span>
                </div>`
              : ""
          }
        </header>
      </div>
    `
  }

  render() {
    if (!this.address) {
      return html``
    }
    if (this.loading) {
      return this.renderSkeleton()
    }
    if (this.error || !this.details) {
      return this.renderUnavailable()
    }
    return this.map ? this.renderCard() : this.renderSummary()
  }
}

customElements.define("network-location", NetworkLocation)
