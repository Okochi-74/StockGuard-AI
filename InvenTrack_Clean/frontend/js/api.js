/** Auth-aware API wrapper. Token is kept in sessionStorage, not localStorage. */
export function getAuthToken() { return sessionStorage.getItem("inventrack_token"); }
export function saveAuthSession(data) { sessionStorage.setItem("inventrack_token", data.access_token); sessionStorage.setItem("inventrack_user", JSON.stringify(data.user)); }
export function clearAuthSession() { sessionStorage.removeItem("inventrack_token"); sessionStorage.removeItem("inventrack_user"); }
export function getAuthUser() { try { return JSON.parse(sessionStorage.getItem("inventrack_user") || "null"); } catch { return null; } }
export async function apiRequest(path, options = {}) {
  const token=getAuthToken();
  const headers={ ...(options.body instanceof FormData ? {} : {"Content-Type":"application/json"}), ...(token ? {Authorization:`Bearer ${token}`} : {}), ...(options.headers || {}) };
  const response=await fetch(path,{...options,headers});
  if(!response.ok){ let message=`Request failed (${response.status})`; try{const body=await response.json();message=body.detail||message;}catch{} if(response.status===401 && !path.startsWith("/api/auth/")){clearAuthSession();window.dispatchEvent(new Event("inventrack:auth-expired"));} throw new Error(message); }
  const type=response.headers.get("content-type")||""; return type.includes("application/json")?response.json():response;
}
