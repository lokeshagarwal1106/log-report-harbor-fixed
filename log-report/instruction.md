Read `/app/access.log` and create `/app/report.json`.

Success criteria:

1. Read the input only from `/app/access.log` and do not modify that file.
2. Write `/app/report.json` as a valid JSON object within 120 seconds.
3. The JSON object must have exactly these keys and no others: `total_requests`, `unique_ips`, and `top_path`.
4. `total_requests` must be an integer equal to the number of nonblank lines in `/app/access.log`.
5. `unique_ips` must be an integer equal to the number of distinct first whitespace-delimited fields among the nonblank log lines.
6. `top_path` must be a string equal to the request path that appears most often in the quoted HTTP request field.

The required JSON schema is:

```json
{
  "total_requests": 0,
  "unique_ips": 0,
  "top_path": "/example"
}
```

You have 120 seconds to complete this task.
