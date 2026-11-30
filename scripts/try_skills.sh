#!/bin/bash
# Run every analysis skill once in the sandbox against the demo data (docker exec localda-agent bash /workspace/…).
# Used to check the skills end to end; the expected findings are noted beside each call.
set -u
cd /workspace
run() { echo; echo "##### da skill run $*"; da skill run "$@" 2>&1 | head -40; echo "exit=$?"; }

da pull erp "SELECT CAST(txn_ts AS date) AS day, branch_code, txn_type, channel, amount FROM core.transactions WHERE status = 'posted'" --as sk_posted | head -3

# six planted branch-days with 10x the usual number of withdrawals
run anomaly --sql "SELECT branch_code, day FROM cache.sk_posted WHERE txn_type = 'withdrawal'" --group branch_code --date day --count --ratio 10 --name sk_anomaly
# fee income per month, 18 months
run trend --sql "SELECT day, amount FROM cache.sk_posted WHERE txn_type = 'fee'" --date day --value amount --freq M --name sk_trend
run forecast --sql "SELECT day, amount FROM cache.sk_posted WHERE txn_type = 'fee'" --date day --value amount --freq M --horizon 3 --name sk_forecast
# which branches carry the fee income
run pareto --sql "SELECT branch_code, amount FROM cache.sk_posted WHERE txn_type = 'fee'" --group branch_code --value amount --name sk_pareto
# loan defaults: Self-Employed highest (15.3%), Salaried lowest (11.3%); drivers of default
run groups --table lending.lending.loans --group employment_type --value defaulted --a Self-Employed --b Salaried
run drivers --table lending.lending.loans --target defaulted --exclude "loan_id,customer_id" --name sk_drivers
run segment --table lending.lending.loans --features "principal,interest_rate,credit_score,debt_to_income" --id loan_id --name sk_segments
# things that must fail politely
run trend --table lending.lending.loans --date no_such_column --value principal
run nosuchskill --table x
da drop sk_posted >/dev/null; da drop sk_segments >/dev/null
ls -la outputs | grep sk_ | awk '{print $5, $9}'
