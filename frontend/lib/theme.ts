/** The choice is kept in a cookie so the server renders the right theme and pages never flash. */
export const THEME_COOKIE = "payroll-theme";
export const themeClass = (value: string | undefined) => (value === "dark" ? "dark" : "");
