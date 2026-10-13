# Frontend

The interface uses React, TypeScript, and Vite. Run `npm ci`, then `npm run dev -- --host 127.0.0.1`. The development backend defaults to `http://localhost:8000`; override it with `VITE_BACKEND_URL` when needed.

Run `npm test` and `npm run build` before proposing a change. The production build goes into ignored `dist/`. Production requests use the page's origin by default, so deployment must proxy API and WebSocket traffic to the backend.
