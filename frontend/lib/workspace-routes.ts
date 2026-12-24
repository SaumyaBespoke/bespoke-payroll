import type { Section } from "../components/shell";

export const workspacePaths: Record<Section, string> = {
  dashboard: "/dashboard",
  runs: "/payslips",
  employees: "/employees",
  tax: "/annual-tax",
  audit: "/audit-history",
  settings: "/settings",
};

export function workspaceSection(pathname: string): Section | undefined {
  return (Object.keys(workspacePaths) as Section[]).find(section => workspacePaths[section] === pathname);
}
