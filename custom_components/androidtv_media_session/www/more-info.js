class AndroidTVMediaSessionMoreInfo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._properties = {};
  }

  connectedCallback() {
    if (!this._control) {
      // The native content loads its own control, even without Lovelace helpers.
      this._control = document.createElement("more-info-content");
      this._position = document.createElement("div");
      this._position.className = "media-position";
      this._position.style.cssText =
        "padding:8px 16px;color:var(--secondary-text-color);" +
        "font-variant-numeric:tabular-nums";
      this._source = document.createElement("a");
      this._source.target = "_blank";
      this._source.rel = "noopener noreferrer";
      this._source.textContent = "Cover: TVmaze";
      this._source.style.cssText =
        "display:block;text-align:right;font-size:12px;padding:8px;" +
        "color:var(--secondary-text-color)";
      this.shadowRoot.append(this._control, this._position, this._source);
    }
    this._update();
  }

  disconnectedCallback() {
    clearInterval(this._positionTimer);
    this._positionTimer = undefined;
  }

  _update() {
    if (!this._control) return;
    const state = this._properties.stateObj;
    let displayState = state;
    if (state) {
      const attributes = { ...state.attributes };
      // Remove only the view's override to avoid recursively selecting ourselves.
      delete attributes.custom_ui_more_info;
      if (attributes.media_subtitle) {
        attributes.media_content_type = "playlist";
        attributes.media_playlist = attributes.media_subtitle;
      }
      displayState = { ...state, attributes };
    }
    Object.assign(this._control, this._properties, { stateObj: displayState });
    const source = state?.attributes.media_image_source;
    this._source.textContent = source?.startsWith("https://www.amazon.de/")
      ? "Cover: Prime Video"
      : "Cover: TVmaze";
    this._source.style.display =
      source && state.attributes.entity_picture ? "block" : "none";
    if (source) this._source.href = source;
    else this._source.removeAttribute("href");
    this._updatePosition();
  }

  _updatePosition() {
    const state = this._properties.stateObj;
    const attributes = state?.attributes || {};
    const show =
      ["playing", "paused", "buffering"].includes(state?.state) &&
      Number.isFinite(attributes.media_position) &&
      attributes.media_position >= 0 &&
      !(Number.isFinite(attributes.media_duration) && attributes.media_duration > 0);
    this._position.hidden = !show;
    const ticking = show && state.state === "playing" && this.isConnected;
    if (ticking && this._positionTimer === undefined) {
      this._positionTimer = setInterval(() => this._updatePosition(), 1000);
    } else if (!ticking) {
      clearInterval(this._positionTimer);
      this._positionTimer = undefined;
    }
    if (!show) {
      this._position.textContent = "";
      return;
    }
    let position = attributes.media_position;
    const updated = Date.parse(attributes.media_position_updated_at);
    if (state.state === "playing" && Number.isFinite(updated)) {
      const speed = Number.isFinite(attributes.playback_speed)
        ? attributes.playback_speed
        : 1;
      position += Math.max(0, (Date.now() - updated) / 1000) * speed;
    }
    const seconds = Math.max(0, Math.floor(position));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const clock =
      (hours ? `${hours}:${String(minutes).padStart(2, "0")}` : String(minutes)) +
      `:${String(seconds % 60).padStart(2, "0")}`;
    const unknown = this._properties.hass?.language?.startsWith("de")
      ? "Gesamtdauer unbekannt"
      : "total duration unknown";
    this._position.textContent = `Position: ${clock} (${unknown})`;
  }
}

for (const property of ["hass", "stateObj", "entry", "editMode", "data"]) {
  Object.defineProperty(AndroidTVMediaSessionMoreInfo.prototype, property, {
    get() {
      return this._properties[property];
    },
    set(value) {
      this._properties[property] = value;
      this._update();
    },
  });
}

if (!customElements.get("more-info-androidtv-media-session")) {
  customElements.define(
    "more-info-androidtv-media-session",
    AndroidTVMediaSessionMoreInfo
  );
}
