const REQUEST_TIMEOUT_MS = 3000

let profilePromise

export function fetchUserProfile() {
  return (profilePromise ??= fetch(
    document.querySelector('meta[name="user-profile-url"]')?.content,
    { signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) },
  )
    .then((response) => (response.status === 200 ? response.json() : null))
    .catch(() => null))
}
