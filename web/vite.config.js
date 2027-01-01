import react from "@vitejs/plugin-react";

// Small images stay files, because the server's security policy blocks images written into the page.
export default { plugins: [react()], build: { assetsInlineLimit: 0, rollupOptions: { input: ["index.html", "privacy.html"] } } };
