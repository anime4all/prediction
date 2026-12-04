// Use a Worker-compatible timeout without depending on AbortSignal.timeout.
export async function fetchWithTimeout(url, options, milliseconds) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), milliseconds);
  try {
    return await fetch(url.toString(), {...options, redirect:'manual', signal:controller.signal});
  } finally {
    clearTimeout(timer);
  }
}
