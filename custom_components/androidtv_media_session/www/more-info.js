class AndroidTVMediaSessionMoreInfo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._properties = {};
  }

  connectedCallback() {
    if (this._control) return;
    // The native content loads its own control, even without Lovelace helpers.
    this._control = document.createElement("more-info-content");
    this._source = document.createElement("a");
    this._source.target = "_blank";
    this._source.rel = "noopener noreferrer";
    this._source.textContent = "Cover: TVmaze";
    this._source.style.cssText =
      "display:block;text-align:right;font-size:12px;padding:8px;" +
      "color:var(--secondary-text-color)";
    this.shadowRoot.append(this._control, this._source);
    this._update();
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
    this._source.style.display =
      source && state.attributes.entity_picture ? "block" : "none";
    if (source) this._source.href = source;
    else this._source.removeAttribute("href");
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
