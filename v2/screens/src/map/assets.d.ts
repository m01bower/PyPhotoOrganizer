/** Vite gives the address of a file imported with ?url (the bundled MapLibre worker). */
declare module "*?url" {
  const url: string;
  export default url;
}
