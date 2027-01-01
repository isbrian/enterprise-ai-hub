import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

// 後台掛在 FastAPI 的 /static/admin/ 之下（StaticFiles 掛載 static/）。
// build 產物輸出到 ../static/admin，emptyOutDir 只清該目錄，
// 不影響 static/ 其他檔案（admin.html 骨架、legacy-demo、ai-widget）。
// 開發模式：npm run dev 後，API 路徑 proxy 到本機 uvicorn :8000。
const apiPrefixes = [
  '/health', '/chat', '/predict', '/agent', '/tickets',
  '/etl', '/extract', '/nl2sql',
];

export default defineConfig({
  plugins: [vue()],
  base: '/static/admin/',
  build: {
    outDir: '../static/admin',
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      apiPrefixes.map((prefix) => [
        prefix,
        { target: 'http://localhost:8000', changeOrigin: true },
      ]),
    ),
  },
});
