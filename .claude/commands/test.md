Validate the remember system is working end-to-end:

1. Check the package is installed: `pip show remember`
2. Check database connectivity: `remember stats`
   - If it fails, check REMEMBER_PGHOST, REMEMBER_PGPORT, REMEMBER_PGDB env vars
3. Check if sessions are indexed: `remember sessions`
   - If empty, run `remember-index` to index available sessions
4. Test semantic search: `remember search "test query" --limit 3`
5. Test exact search: `remember search --mode exact "test" --limit 3`
6. Test fuzzy search: `remember search --mode fuzzy "test" --limit 3`
7. If using remote mode, check API health: `curl $REMEMBER_API_URL/health`

Report which components are working and which need attention.
