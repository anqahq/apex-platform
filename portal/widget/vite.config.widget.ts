import react from '@vitejs/plugin-react'
import { resolve } from 'path'
import { defineConfig } from 'vite'

// __dirname = portal/widget/ (Vite runs config in CommonJS context via esbuild)
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  build: {
    lib: {
      entry: resolve(__dirname, 'src/index.tsx'),
      name: 'ApexWidget',
      formats: ['iife'],
    },
    rollupOptions: {
      output: {
        entryFileNames: 'widget.js',
        // React must be bundled in — this widget runs on third-party pages
        inlineDynamicImports: true,
      },
    },
    outDir: resolve(__dirname, '../public'),
    emptyOutDir: false,
    minify: true,
    sourcemap: false,
  },
  define: {
    // Required for React to tree-shake dev-only code
    'process.env.NODE_ENV': '"production"',
  },
})
