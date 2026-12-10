(function (global) {
  "use strict";

  const TAHtml = global.TAHtml;
  const utils = TAHtml.utils;

  class DisplayRendererManager {
    constructor(options) {
      this.displayRoot = options.displayRoot;
      this.onFrameReceived = typeof options.onFrameReceived === "function" ? options.onFrameReceived : null;
      this.onSocketOpen = typeof options.onSocketOpen === "function" ? options.onSocketOpen : null;
      this.onSocketClose = typeof options.onSocketClose === "function" ? options.onSocketClose : null;
      this.onSocketError = typeof options.onSocketError === "function" ? options.onSocketError : null;

      this.displaySocket = null;
      this.displaySocketConfig = {
        url: null,
        binaryType: null,
      };

      this.renderer = {
        id: null,
        scriptPath: null,
        loadPromise: null,
      };

      this.lastDisplaySize = {
        displayWidth: 1,
        displayHeight: 1,
        windowWidth: 1,
        windowHeight: 1,
      };
    }

    // cssSize (teslalinux, the Native preset): the display's exact CSS size, so that each stream pixel
    // is one screen pixel; the container centres it and clips the rounding pixels beyond the window
    applyDisplaySize(width, height, cssSize) {
      const safeWidth = Math.max(1, Math.round(width));
      const safeHeight = Math.max(1, Math.round(height));

      let cssWidth;
      let cssHeight;
      if (cssSize && cssSize.width > 0 && cssSize.height > 0) {
        cssWidth = cssSize.width;
        cssHeight = cssSize.height;
      } else {
        // teslalinux: the stream's size is the viewport's rounded to the encoder's steps (H.264: 16,
        // display-controller.js _calculateOptimalSize), so its shape differs from the window's by up to
        // a step (the Model 3's 1183x920: 1072x832, 0.2%), and fitting it whole left a thin black bar.
        // A difference up to FILL_MAX fills the window instead: the picture's edges beyond it (at most
        // 0.75% a side, a pixel or two) are clipped by #home-stage, and touches still map through the
        // picture's own rectangle. A larger one (JPEG's steps of 64, a window of another shape) is
        // fitted whole, so the app's buttons never move to the window's edge.
        const FILL_MAX = 0.015;
        const viewport = utils.getViewportSize();
        const sx = viewport.width / safeWidth;
        const sy = viewport.height / safeHeight;
        const scale = Math.max(sx, sy) / Math.min(sx, sy) - 1 <= FILL_MAX ? Math.max(sx, sy) : Math.min(sx, sy);
        cssWidth = Math.max(1, Math.ceil(safeWidth * scale));
        cssHeight = Math.max(1, Math.ceil(safeHeight * scale));
      }

      this.displayRoot.style.width = String(cssWidth) + "px";
      this.displayRoot.style.height = String(cssHeight) + "px";
      this.displayRoot.style.aspectRatio = String(safeWidth) + " / " + String(safeHeight);

      this.lastDisplaySize = {
        displayWidth: safeWidth,
        displayHeight: safeHeight,
        windowWidth: cssWidth,
        windowHeight: cssHeight,
      };

      this.updateRendererRuntimeConfig(this.lastDisplaySize);
      return this.lastDisplaySize;
    }

    async ensureDisplaySocket(options) {
      const remoteDisplayState = options.remoteDisplayState;
      const socketUrl = options.displayWebSocket;
      const rendererInfo = this._rendererInfoForId(remoteDisplayState.renderer);

      if (this.renderer.scriptPath && this.renderer.scriptPath !== rendererInfo.scriptPath) {
        global.location.reload();
        return;
      }

      await this._ensureRendererScript(rendererInfo);

      if (
        this.displaySocket &&
        this.displaySocketConfig.url === socketUrl &&
        this.displaySocketConfig.binaryType === rendererInfo.binaryType
      ) {
        this.updateRendererRuntimeConfig();
        return;
      }

      this._closeDisplaySocket();

      this.displaySocketConfig = {
        url: socketUrl,
        binaryType: rendererInfo.binaryType,
      };

      const socket = new ReconnectingWebSocket(socketUrl, null, {
        binaryType: rendererInfo.binaryType,
        reconnectInterval: 150,
        maxReconnectInterval: 1000,
        reconnectDecay: 1.2,
        timeoutInterval: 900,
      });

      socket.onopen = () => {
        TAHtml.log("Display websocket connected");
        if (typeof this.onSocketOpen === "function") {
          try {
            this.onSocketOpen();
          } catch (_error) {
            // no-op
          }
        }
        this.updateRendererRuntimeConfig();
      };
      socket.onclose = () => {
        TAHtml.log("Display websocket closed");
        if (typeof this.onSocketClose === "function") {
          try {
            this.onSocketClose();
          } catch (_error) {
            // no-op
          }
        }
      };
      socket.onerror = (error) => {
        TAHtml.log("Display websocket error: " + String(error));
        if (typeof this.onSocketError === "function") {
          try {
            this.onSocketError(error);
          } catch (_error) {
            // no-op
          }
        }
      };
      socket.onmessage = (event) => {
        if (typeof this.onFrameReceived === "function") {
          try {
            this.onFrameReceived();
          } catch (_error) {
            // no-op
          }
        }
        if (typeof global.drawDisplayFrame === "function") {
          global.drawDisplayFrame(event.data);
        }
      };

      this.displaySocket = socket;
    }

    updateRendererRuntimeConfig(config) {
      if (typeof global.updateDisplayRendererConfig !== "function") {
        return;
      }

      if (config) {
        global.updateDisplayRendererConfig(config);
        return;
      }

      // teslalinux: the root's fractional size (Native's pixel-for-pixel CSS size; clientWidth rounds)
      const box = this.displayRoot.getBoundingClientRect();
      const width = box.width > 0 ? box.width : Math.max(1, Math.round(this.displayRoot.clientWidth || global.innerWidth || 1));
      const height = box.height > 0 ? box.height : Math.max(1, Math.round(this.displayRoot.clientHeight || global.innerHeight || 1));

      global.updateDisplayRendererConfig({
        displayWidth: this.lastDisplaySize.displayWidth,
        displayHeight: this.lastDisplaySize.displayHeight,
        windowWidth: width,
        windowHeight: height,
      });
    }

    closeDisplaySocket() {
      this._closeDisplaySocket();
    }

    _closeDisplaySocket() {
      if (this.displaySocket) {
        this.displaySocket.close();
        this.displaySocket = null;
      }
    }

    _rendererInfoForId(rendererId) {
      switch (utils.toInt(rendererId, 0)) {
        case 2:
          return {
            id: 2,
            scriptPath: "./js/display/renderers/h264-broadway/h264Brodway.js",
            binaryType: "arraybuffer",
          };
        case 1:
          return {
            id: 1,
            scriptPath: "./js/display/renderers/h264-webcodecs/h264WebCodecs.js",
            binaryType: "arraybuffer",
          };
        case 0:
        default:
          return {
            id: 0,
            scriptPath: "./js/display/renderers/mjpeg/mjpeg.js",
            binaryType: "blob",
          };
      }
    }

    _ensureRendererScript(rendererInfo) {
      if (
        this.renderer.scriptPath === rendererInfo.scriptPath &&
        typeof global.drawDisplayFrame === "function"
      ) {
        return Promise.resolve();
      }

      if (this.renderer.loadPromise) {
        return this.renderer.loadPromise;
      }

      global.displayWidth = this.lastDisplaySize.displayWidth;
      global.displayHeight = this.lastDisplaySize.displayHeight;

      this.renderer.id = rendererInfo.id;
      this.renderer.scriptPath = rendererInfo.scriptPath;

      this.renderer.loadPromise = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = rendererInfo.scriptPath;
        script.async = true;
        script.onload = () => {
          this.renderer.loadPromise = null;
          resolve();
        };
        script.onerror = (error) => {
          this.renderer.loadPromise = null;
          reject(error);
        };
        document.head.appendChild(script);
      });

      return this.renderer.loadPromise;
    }
  }

  TAHtml.DisplayRendererManager = DisplayRendererManager;
})(window);
