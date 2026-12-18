# ChainSnitch frontend

Run `npm ci` and `npm run dev` with Node.js 22.18+ and open [localhost:3000](http://localhost:3000). Set `CHAINSNITCH_API` in `.env.local` to change the upstream origin from `http://127.0.0.1:8000`. The Next.js route passes through HTTP and SSE. Model credentials stay on the backend.

[Ronin example](http://localhost:3000/#example) opens the completed sample from `contract/ronin_events.json`. Use Replay to watch the events. This hand-assembled example is separate from recorded runs. The root view defaults to the example when the service is unreachable or Grok is unconfigured.

[New case](http://localhost:3000/#new) loads presets and recordings. [Cases](http://localhost:3000/#cases) opens case history. Select an address to inspect it or steer an active investigation. Click a transfer or evidence reference for its original record.

`contract/types.ts` and the example are unmodified copies from ChainSnitch. Run `npm test`, `npm run typecheck` and `npm run build` to check the client.
