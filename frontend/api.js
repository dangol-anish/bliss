function validationMessage(errors) {
  if (!Array.isArray(errors)) return null;
  const fields = new Set(errors.map(error => error?.loc?.at?.(-1)).filter(Boolean));
  if (fields.has("url")) return "Enter a supported Webtoon or Weeb Central series link.";
  if (fields.has("start") || fields.has("end")) {
    return "Enter a valid chapter range. Positions start at 1, and To must be the same as or later than From.";
  }
  if (fields.has("series") || fields.has("chapter")) return "Choose the series and chapter again.";
  if (fields.has("minimum") || fields.has("maximum")) return "Enter valid split heights; the minimum must be no greater than the maximum.";
  return "Some selections or settings are invalid. Check them and try again.";
}

async function responseMessage(response, fallback) {
  const type = response.headers.get("content-type") || "";
  if (!type.includes("application/json")) return null;
  try {
    const body = await response.clone().json();
    if (typeof body?.detail === "string") return body.detail;
    if (typeof body?.error === "string") return body.error;
    return validationMessage(body?.detail) || fallback;
  } catch {
    return fallback;
  }
}

export async function apiFetch(path, options = {}, fallback = "Bliss could not complete that action.") {
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new Error("Bliss could not reach its local server. Make sure Bliss is running, then reload this page.");
  }

  if (!response.ok) {
    const detail = await responseMessage(response, fallback);
    const normalized = detail?.trim().toLowerCase();
    if (response.status === 404 && (!normalized || normalized === "not found" || detail === fallback)) {
      throw new Error("Bliss could not find that saved item. Refresh the page and select it again.");
    }
    if (response.status === 405 && (!normalized || normalized === "method not allowed" || detail === fallback)) {
      throw new Error("Bliss could not perform that action. Reload the page; if it happens again, restart Bliss.");
    }
    if (response.status >= 500 && (!normalized || normalized === "internal server error" || detail === fallback)) {
      throw new Error("Bliss hit a problem while working. Your saved chapters are still in place; try again, and contact support if it repeats.");
    }
    if (detail && detail !== fallback) throw new Error(detail);
    if (response.status >= 500) throw new Error("Bliss hit a problem while working. Your saved chapters are still in place; try again, and contact support if it repeats.");
    throw new Error(detail || fallback);
  }
  return response;
}

export async function apiRequest(path, options = {}, fallback = "Bliss could not complete that action.") {
  const response = await apiFetch(path, options, fallback);
  if (response.status === 204) return null;
  try {
    return await response.json();
  } catch {
    throw new Error("Bliss finished the request but sent an unreadable response. Reload the page before trying again.");
  }
}
