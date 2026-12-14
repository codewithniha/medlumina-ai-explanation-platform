export function previewPath(path: string) {
  return (process.env.NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH ?? '') + path
}
