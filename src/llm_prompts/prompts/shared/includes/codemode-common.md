- MUST put independent reads in one script.
- MUST run at most 8 parallel calls to one server or API in a script. Batch the rest.
- MUST chain a dependent call in the same script where its input follows from the previous result.
- When a result is truncated, MUST find the tool's paging or filter docs, then fetch every page in one script.
- MUST NOT `.slice()` a result you have not seen, nor return a web/page/doc read (any tool fetching a page or URL) whole - filter by match.
- MUST print rejected results from `Promise.allSettled`.{% if has_fai_feature("mcp-error-rejects") %} An MCP result with `isError` rejects too.{% endif +%}
- MUST run a write that targets what another call creates after that call, never in the same `Promise.allSettled` batch.
- Where a script knows the expected result (a count, a field, a status, a match), it MUST check it in code.
  It MUST return only the failures or a short pass line, not the raw output, except a build or test runner's output.
  A script that parses output before a write MUST check the parsed fields first. On a failed check, it MUST return the raw sample around the failed field and MUST NOT write.
- Where a named tool is not available, MUST report it missing and stop - MUST NOT look for a substitute.
- MUST take each name, ID or value a call passes (a tool, a server's sub-tool or command, an entity and its project, a relation type)
  from the task, the tool's schema, a search or a list result, never guess it.
  Where no source names a server's sub-tool, MUST run the server's list or tools command first.
