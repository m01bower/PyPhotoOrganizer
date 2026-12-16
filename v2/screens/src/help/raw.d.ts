/** Vite gives the text of a file imported with ?raw (the Help pages). */
declare module "*.md?raw" {
  const text: string;
  export default text;
}
