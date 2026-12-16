# Time Off Approval up to Today

Officers who enter everybody's time off, and approve only what is over or today's.

Odoo approves whatever a Time Off officer enters, at once. With this module, an officer
ticked **Time Off: approves up to today only** (Settings > Users > the user) still enters
time off for anyone, and time off ending today or earlier is approved as before. Time off
that runs to a later date is saved *To Approve* for the employee's approver or an
administrator; the officer is not offered Approve / Validate on it, and never approves their own
time off. (Odoo already asks for an approved request to be set back before its dates
change; moved past today, it waits for the approver again.)
