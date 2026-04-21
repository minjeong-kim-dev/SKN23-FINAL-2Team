/** document API용 X-API-Key 헤더 (licenses 연동 org 검증) */

export function getDocumentApiHeaders(): Record<string, string> {
  const key = localStorage.getItem("skn23_api_key")?.trim() || "";
  if (!key) return {};
  return { "X-API-Key": key };
}

export function getAgentApiHeaders(): Record<string, string> {
  return getDocumentApiHeaders();
}
