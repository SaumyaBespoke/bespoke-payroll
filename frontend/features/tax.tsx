import { useState } from "react";
import {
  Badge,
  Button,
  Card,
  Empty,
  Field,
  Heading,
  Notice,
  Select,
  Table,
  td,
} from "../components/ui";
import { download, month, money, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Employee, TaxResult } from "../lib/types";
export function AnnualTax() {
  const [employee, setEmployee] = useState("");
  const [period, setPeriod] = useState(month());
  const now = new Date();
  const yr = now.getFullYear() - (now.getMonth() < 3 ? 1 : 0);
  const [year, setYear] = useState(`${yr}-${String(yr + 1).slice(-2)}`);
  const people = useQuery(
    () => request<{ employees: Employee[] }>("employees?limit=100"),
    [],
  );
  const data = useQuery(
    () =>
      employee
        ? request<{ computations: TaxResult[] }>(
            "getEmployeeAnnualTax?" +
              query({ employee_id: employee, tax_year: year }),
          )
        : Promise.resolve({ computations: [] }),
    [employee, year],
  );
  const action = useAction();
  function perform(path: string, body: unknown, message: string) {
    action.run(async () => {
      await request(path, "POST", body);
      data.refresh();
    }, message);
  }
  return (
    <>
      <Heading
        title="Annual tax"
        description="Calculate, review and download employee tax statements."
      />
      <Card>
        <form
          className="grid gap-4 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault();
            perform(
              "calculateAnnualTax",
              {
                employee_user_id: employee,
                tax_year: year,
                as_of_period: period,
              },
              "Annual tax calculated",
            );
          }}
        >
          <Select
            label="Employee"
            required
            value={employee}
            onChange={(e) => setEmployee(e.target.value)}
          >
            <option value="">Select employee</option>
            {people.data?.employees.map((item) => (
              <option value={item.employee_id} key={item.employee_id}>
                {item.full_name}
              </option>
            ))}
          </Select>
          <Field
            label="Financial year"
            required
            value={year}
            onChange={(e) => setYear(e.target.value)}
          />
          <Field
            label="As of month"
            required
            type="month"
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
          />
          <Button
            className="self-end"
            type="submit"
            disabled={!employee || action.busy}
          >
            Calculate tax
          </Button>
        </form>
        {people.error && <Notice error>{people.error}</Notice>}
        {data.error && <Notice error>{data.error}</Notice>}
        {action.error && <Notice error>{action.error}</Notice>}
        {action.message && <Notice>{action.message}</Notice>}
        <div className="mt-6">
          <Table
            headers={[
              "Version",
              "Status",
              "Taxable income",
              "Annual tax",
              "Monthly TDS",
              "Actions",
            ]}
          >
            {data.data?.computations.map((item) => (
              <tr key={item.tax_computation_code}>
                <td className={td}>{item.version}</td>
                <td className={td}>
                  <Badge status={item.lifecycle_status} />
                </td>
                <td className={td}>{money(item.taxable_income)}</td>
                <td className={td}>{money(item.projected_annual_tax)}</td>
                <td className={td}>{money(item.recommended_monthly_tds)}</td>
                <td className={td}>
                  {item.lifecycle_status === "draft" && (
                    <Button
                      variant="ghost"
                      disabled={action.busy}
                      onClick={() =>
                        perform(
                          "reviewAnnualTax",
                          { tax_computation_code: item.tax_computation_code },
                          "Tax reviewed",
                        )
                      }
                    >
                      Review
                    </Button>
                  )}
                  {item.lifecycle_status === "reviewed" && (
                    <Button
                      variant="ghost"
                      disabled={action.busy}
                      onClick={() =>
                        perform(
                          "publishAnnualTax",
                          { tax_computation_code: item.tax_computation_code },
                          "Tax published",
                        )
                      }
                    >
                      Publish
                    </Button>
                  )}
                  {item.lifecycle_status === "published" && (
                    <Button
                      variant="ghost"
                      onClick={() =>
                        action.run(async () =>
                          download(
                            await pdf(
                              "downloadAnnualTaxStatement?" +
                                query({
                                  tax_computation_code:
                                    item.tax_computation_code,
                                }),
                            ),
                            `tax-${year}.pdf`,
                          ),
                        )
                      }
                    >
                      Download PDF
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </Table>
          {!data.data?.computations.length && (
            <Empty>
              {employee
                ? "No computations for this employee and year."
                : "Select an employee to view tax history."}
            </Empty>
          )}
        </div>
      </Card>
    </>
  );
}
