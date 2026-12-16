# Payroll - India

Indian statutory payroll for *Payroll* (`ebshel_hr_payroll`).

- **The India – Monthly Salary structure**:
  - **Earnings**: Basic, DA, HRA, City Compensatory and Special Allowance.
  - **Employee deductions**:
    - PF on Basic + DA earned, up to the wage ceiling (or on the whole wage)
    - ESI while the month's earnings are within the ceiling
    - Professional tax, in the two months you choose, from the state's half-yearly slab or the amount the local body assessed
    - Welfare fund
    - Income tax (TDS), projected from the month under the new or old regime, or a fixed monthly amount
  - **Employer contributions**: PF split into pension (EPS) and provident fund, EDLI and admin charges, ESI and welfare fund.
- **Dated parameters and slabs**: every rate, ceiling and tax band can be changed by adding a new value from the day it applies.
- **Employee data**: UAN, PF member ID, ESI IP number, PAN, father / husband name, designation code, tax regime, and who is covered by PF, ESI and the welfare fund.
- **Files**:
  - the **Kerala Wage Protection System wage register**, with the 44 columns of the Labour Commissionerate's sheet; each component and entry is mapped to its column. It comes as an Excel 97-2003 file (.xls, like the upload sheet; needs the xlwt library) or as .xlsx. One register a month covers every pay run of the month; a box on each salary structure says whether its people are in it. The register prints the employee's legal name and, when set, a designation of its own; the Days of attendance column counts paid days, the month's days in service or the days worked (a setting),
  - the **EPF ECR** return,
  - the **ESIC** monthly contribution sheet.
- UAN, ESI number and PAN are printed on the payslip.

The figures shipped as parameters and slabs (PF ₹15,000 ceiling, ESI ₹21,000 ceiling and 0.75% / 3.25%, Kerala professional tax bands, welfare fund ₹50, income tax bands from FY 2025-26) are starting values. Check them against the current notifications.
