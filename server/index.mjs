import { connect, createApp } from './app.mjs';

const port = Number(process.env.PORT || 5173);
const { pool, listener } = await connect();
createApp({ pool, listener }).listen(port, () => {
  console.log(`Squishie Lab is open at http://localhost:${port}`);
});
