export const homeFor = (role) => (role === "admin" ? "/admin" : role === "demo" ? "/play" : "/app");
