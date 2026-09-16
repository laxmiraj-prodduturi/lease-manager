import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // Bound to 127.0.0.1 on a port no other local project uses. Both the
    // host and the port matter: a Docker container publishing the same
    // port binds the IPv6 wildcard ([::]:PORT), and since Node and most
    // browsers resolve "localhost" to ::1 first, that container would
    // silently answer requests meant for this app.
    host: "127.0.0.1",
    port: 5180,
    // Fail loudly instead of hopping to the next free port - a shifting
    // dev URL is how you end up looking at someone else's app.
    strictPort: true,
    proxy: {
      // 127.0.0.1, never "localhost", for the same IPv6 reason as above.
      "/api": "http://127.0.0.1:8010",
    },
  },
});
