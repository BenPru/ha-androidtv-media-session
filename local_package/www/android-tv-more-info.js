class WohnzimmerTvMoreInfo extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._properties = {};
    this._artworkObserver = new MutationObserver(() => this._syncArtworkLink());
  }

  connectedCallback() {
    if (!this._loading) {
      this._loading = true;
      this._load();
    }
    this._update();
    Promise.all([
      customElements.whenDefined("more-info-content"),
      customElements.whenDefined("more-info-media_player"),
    ]).then(() => this._syncArtworkLink());
  }

  disconnectedCallback() {
    clearInterval(this._positionTimer);
    this._positionTimer = undefined;
    clearInterval(this._adTimerInterval);
    this._adTimerInterval = undefined;
    this._artworkObserver.disconnect();
  }

  _load() {
    try {
      this._control = document.createElement("more-info-content");
      this._control.addEventListener("click", (event) => this._openProgrammeInfo(event), true);
      this._control.addEventListener("keydown", (event) => {
        if (event.key === "Enter") this._openProgrammeInfo(event);
      }, true);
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
        "text-align:right;font-size:12px;padding:8px;color:var(--secondary-text-color)";
      this._adTimer = document.createElement("div");
      this._adTimer.style.cssText = "padding:8px 16px";
      this._adButton = document.createElement("button");
      this._adButton.type = "button";
      this._adButton.style.cssText =
        "width:100%;padding:12px;border:1px solid var(--divider-color);" +
        "border-radius:var(--ha-border-radius-md,8px);cursor:pointer;" +
        "background:var(--card-background-color);color:var(--primary-text-color);" +
        "font:inherit;font-variant-numeric:tabular-nums";
      this._adError = document.createElement("div");
      this._adError.setAttribute("role", "alert");
      this._adError.style.cssText = "color:var(--error-color);padding-top:4px";
      this._adButton.addEventListener("click", () => this._toggleAdTimer());
      this._adTimer.append(this._adButton, this._adError);
      this.shadowRoot.append(this._control, this._position, this._adTimer, this._source);
      this._update();
    } catch (error) {
      console.error("Wohnzimmer-TV-Dialog konnte nicht geladen werden", error);
      this.shadowRoot.textContent = "TV-Dialog konnte nicht geladen werden.";
    }
  }

  _update() {
    if (!this._control) return;
    const state = this._properties.stateObj;
    let displayState = state;
    if (state) {
      const attributes = { ...state.attributes };
      // Let the native content select its control instead of recursing into this view.
      delete attributes.custom_ui_more_info;
      if (attributes.app_id === "com.tcl.tv") {
        // Live tuner playback has no play/pause/stop transport.
        attributes.supported_features &= ~(1 | 4096 | 16384);
      }
      displayState = { ...state, attributes };
    }
    if (state?.attributes.media_subtitle) {
      // This projection only changes the native dialog's secondary text, not HA state.
      displayState = {
        ...state,
        attributes: {
          ...displayState.attributes,
          media_content_type: "playlist",
          media_playlist: state.attributes.media_subtitle,
        },
      };
    }
    Object.assign(this._control, this._properties, { stateObj: displayState });
    const source = state?.attributes.media_image_source;
    this._source.textContent = source?.startsWith("https://en.wikipedia.org/wiki/")
      ? "Filmbild: Wikipedia"
      : source?.startsWith("https://www.ardmediathek.de/")
      ? "Bild: ARD Mediathek"
      : source === "https://github.com/tv-logo/tv-logos"
      ? "Senderlogo: tv-logos"
      : source?.startsWith("https://www.amazon.de/")
      ? "Cover: Prime Video"
      : "Cover: TVmaze";
    this._source.hidden = !source || !state.attributes.entity_picture;
    this._source.style.display = this._source.hidden ? "none" : "block";
    if (source) this._source.href = source;
    this._updatePosition();
    this._updateAdTimer();
    this._syncArtworkLink();
  }

  _programmeInfoUrl() {
    const state = this._properties.stateObj;
    const attributes = state?.attributes || {};
    const title = typeof attributes.media_title === "string"
      ? attributes.media_title.trim() : "";
    if (!title || ["off", "unavailable", "unknown"].includes(state.state)) return null;
    const source = attributes.media_image_source;
    if (typeof source === "string" && [
      /^https:\/\/(?:www\.)?tvmaze\.com\/shows\/\d+(?:\/|$)/,
      /^https:\/\/en\.wikipedia\.org\/wiki\/[^?#]+/,
      /^https:\/\/www\.amazon\.de\/(?:gp\/video\/detail|dp)\/[A-Za-z0-9]+(?:[/?#]|$)/,
      /^https:\/\/www\.ardmediathek\.de\/(?:video|film|serie)\/[^?#]+/,
    ].some((pattern) => pattern.test(source))) {
      return source;
    }
    const channel = attributes.media_channel || attributes.app_name;
    const query = channel && channel !== title ? `${channel} ${title}` : title;
    return `https://www.google.com/search?q=${encodeURIComponent(query)}`;
  }

  _syncArtworkLink() {
    this._artworkObserver.disconnect();
    if (!this.isConnected || !this._control) return;
    const content = this._control.shadowRoot;
    const player = content?.querySelector("more-info-media_player")?.shadowRoot;
    for (const root of [content, player]) {
      if (root) this._artworkObserver.observe(root, { childList: true, subtree: true });
    }
    const image = player?.querySelector("img.cover-image");
    if (!image) return;
    const url = this._programmeInfoUrl();
    image.style.cursor = url ? "pointer" : "";
    if (url) {
      image.setAttribute("role", "link");
      image.setAttribute("tabindex", "0");
      image.setAttribute("title", "Sendungsinfos öffnen (neuer Tab)");
      image.setAttribute("aria-label",
        `Sendungsinfos zu ${this._properties.stateObj.attributes.media_title} öffnen (neuer Tab)`);
    } else {
      for (const name of ["role", "tabindex", "title", "aria-label"]) {
        image.removeAttribute(name);
      }
    }
  }

  _openProgrammeInfo(event) {
    const image = event.composedPath().find((node) =>
      node instanceof HTMLImageElement && node.classList.contains("cover-image"));
    const url = this._programmeInfoUrl();
    if (!image || !url) return;
    event.preventDefault();
    event.stopPropagation();
    window.open(url, "_blank", "noopener,noreferrer");
  }

  _updateAdTimer() {
    const state = this._properties.stateObj;
    const hass = this._properties.hass;
    const timer = hass?.states?.["timer.android_tv_werbetimer"];
    const satellite =
      !["off", "unavailable", "unknown"].includes(state?.state) &&
      state?.attributes.app_id === "com.tcl.tv" &&
      ["TYPE_DVB_S", "TYPE_DVB_S2"].includes(state?.attributes.tv_delivery_type);
    this._adTimer.hidden = !satellite;
    const active = timer?.state === "active";
    const ticking = satellite && active && this.isConnected;
    if (ticking && this._adTimerInterval === undefined) {
      this._adTimerInterval = setInterval(() => this._updateAdTimer(), 1000);
    } else if (!ticking) {
      clearInterval(this._adTimerInterval);
      this._adTimerInterval = undefined;
    }
    let pending = false;
    try {
      const saved = JSON.parse(
        hass?.states?.["input_text.android_tv_werbetimer"]?.state || "null"
      );
      pending = Number.isInteger(saved?.channel_id) && saved.channel_id >= 0;
    } catch (error) {
      // An uninitialized helper is "unknown", not JSON.
      if (!(error instanceof SyntaxError)) throw error;
    }
    this._adButton.disabled =
      this._adBusy || !timer || ["unavailable", "unknown"].includes(timer.state) ||
      hass?.states?.["script.android_tv_werbetimer"]?.state === "on" ||
      hass?.states?.["script.android_tv_werbetimer_zurueck"]?.state === "on";
    if (active) {
      const end = Date.parse(timer.attributes.finishes_at);
      const seconds = Number.isFinite(end)
        ? Math.max(0, Math.ceil((end - Date.now()) / 1000))
        : 0;
      this._adButton.textContent =
        `Werbetimer ${Math.floor(seconds / 60)}:` +
        `${String(seconds % 60).padStart(2, "0")} · Jetzt zurück`;
    } else {
      this._adButton.textContent = pending
        ? "Werbetimer · Jetzt zurück"
        : "Werbetimer · 7 Minuten";
    }
  }

  async _toggleAdTimer() {
    if (this._adButton.disabled) return;
    this._adBusy = true;
    this._adError.textContent = "";
    this._updateAdTimer();
    try {
      await this._properties.hass.callService("script", "android_tv_werbetimer");
    } catch (error) {
      console.error("Werbetimer fehlgeschlagen", error);
      this._adError.textContent =
        `Werbetimer fehlgeschlagen: ${error.message || String(error)}`;
    } finally {
      this._adBusy = false;
      this._updateAdTimer();
    }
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
  Object.defineProperty(WohnzimmerTvMoreInfo.prototype, property, {
    get() {
      return this._properties[property];
    },
    set(value) {
      this._properties[property] = value;
      this._update();
    },
  });
}

if (!customElements.get("more-info-android-tv-local")) {
  customElements.define("more-info-android-tv-local", WohnzimmerTvMoreInfo);
}
