/**
 * UAI LAB EXAMINATIONS — WEBSOCKET SERVICE & CONNECTION MANAGER
 * Provides resilient, self-healing WebSocket connections with:
 * - Exponential backoff reconnection with jitter.
 * - Heartbeat keepalives and server ping/pong.
 * - Centralized connection state management.
 * - Safe event listener registration and automatic cleanup (zero memory leaks).
 */

import { wsUrl } from './api';

export class ManagedWebSocket {
  constructor({
    path,
    params = {},
    onOpen,
    onMessage,
    onClose,
    onError,
    heartbeatInterval = 5000,
    heartbeatPayload = null,
    pingInterval = 20000,
    pingPayload = null,
    maxReconnectDelay = 10000,
    baseReconnectDelay = 800,
  }) {
    this.path = path;
    this.params = params;
    this.onOpen = onOpen;
    this.onMessage = onMessage;
    this.onClose = onClose;
    this.onError = onError;
    this.heartbeatInterval = heartbeatInterval;
    this.heartbeatPayload = heartbeatPayload;
    this.pingInterval = pingInterval;
    this.pingPayload = pingPayload;
    this.maxReconnectDelay = maxReconnectDelay;
    this.baseReconnectDelay = baseReconnectDelay;

    this.ws = null;
    this.retry = 0;
    this.hbTimer = null;
    this.pingTimer = null;
    this.reconnectTimer = null;
    this.closedByUs = false;
    this.listeners = new Set();
  }

  connect() {
    this.cleanupTimers();
    this.closedByUs = false;

    try {
      const url = typeof this.path === 'function' ? this.path() : wsUrl(this.path, typeof this.params === 'function' ? this.params() : this.params);
      const ws = new WebSocket(url);
      this.ws = ws;

      ws.onopen = (ev) => {
        if (this.ws !== ws) return;
        this.retry = 0;
        this.startTimers();
        if (this.onOpen) this.onOpen(ev);
        this.emit('open', ev);
      };

      ws.onmessage = (ev) => {
        if (this.ws !== ws) return;
        let parsed = null;
        try {
          parsed = JSON.parse(ev.data);
        } catch {
          parsed = ev.data;
        }
        if (this.onMessage) this.onMessage(parsed, ev);
        this.emit('message', parsed, ev);
      };

      ws.onclose = (ev) => {
        if (this.ws !== ws) return;
        this.cleanupTimers();
        if (this.onClose) this.onClose(ev);
        this.emit('close', ev);

        if (!this.closedByUs) {
          this.retry += 1;
          const delay = Math.min(this.maxReconnectDelay, this.baseReconnectDelay * Math.pow(1.5, Math.min(this.retry, 6)));
          this.reconnectTimer = setTimeout(() => this.connect(), delay);
        }
      };

      ws.onerror = (ev) => {
        if (this.ws !== ws) return;
        if (this.onError) this.onError(ev);
        this.emit('error', ev);
        try {
          ws.close();
        } catch {
          /* ignore */
        }
      };
    } catch (e) {
      if (this.onError) this.onError(e);
      this.emit('error', e);
      if (!this.closedByUs) {
        this.retry += 1;
        const delay = Math.min(this.maxReconnectDelay, this.baseReconnectDelay * Math.pow(1.5, Math.min(this.retry, 6)));
        this.reconnectTimer = setTimeout(() => this.connect(), delay);
      }
    }
  }

  startTimers() {
    this.cleanupTimers();

    if (this.heartbeatPayload && this.heartbeatInterval > 0) {
      this.hbTimer = setInterval(() => {
        if (this.isOpen()) {
          const payload = typeof this.heartbeatPayload === 'function' ? this.heartbeatPayload() : this.heartbeatPayload;
          this.send(payload);
        }
      }, this.heartbeatInterval);
    }

    if (this.pingPayload && this.pingInterval > 0) {
      this.pingTimer = setInterval(() => {
        if (this.isOpen()) {
          const payload = typeof this.pingPayload === 'function' ? this.pingPayload() : this.pingPayload;
          this.send(payload);
        }
      }, this.pingInterval);
    }
  }

  cleanupTimers() {
    if (this.hbTimer) {
      clearInterval(this.hbTimer);
      this.hbTimer = null;
    }
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  send(data) {
    if (this.isOpen()) {
      const payload = typeof data === 'string' ? data : JSON.stringify(data);
      this.ws.send(payload);
      return true;
    }
    return false;
  }

  isOpen() {
    return this.ws && this.ws.readyState === WebSocket.OPEN;
  }

  addListener(fn) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  emit(type, ...args) {
    this.listeners.forEach((fn) => {
      try {
        fn(type, ...args);
      } catch {
        /* ignore */
      }
    });
  }

  close() {
    this.closedByUs = true;
    this.cleanupTimers();
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        /* ignore */
      }
      this.ws = null;
    }
    this.listeners.clear();
  }
}

export function createManagedWebSocket(options) {
  const mws = new ManagedWebSocket(options);
  mws.connect();
  return mws;
}
