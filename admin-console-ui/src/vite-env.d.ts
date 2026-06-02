/// <reference types="vite/client" />

// Allow importing markdown files as raw strings (Vite `?raw`). The User Guide page bundles the
// admin-console manual this way so it renders in-app with no runtime fetch.
declare module '*.md?raw' {
  const content: string;
  export default content;
}
