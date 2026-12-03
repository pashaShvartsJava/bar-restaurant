function getCookie(name) {
    const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const match = document.cookie.match(
        new RegExp("(?:^|;\\s*)" + escaped + "=([^;]*)")
    );

    return match ? decodeURIComponent(match[1]) : null;
}

async function apiFetch(url, options = {}) {
    const csrf = getCookie("csrf_token");
    const headers = new Headers(options.headers || {});

    if (csrf) {
        headers.set("X-CSRF-Token", csrf);
    }

    return fetch(url, {
        credentials: "include",
        ...options,
        headers,
    });
}