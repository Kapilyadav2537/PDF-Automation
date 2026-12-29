# Roadmap


1. Test both scripts with synthetic paper metadata and a mock Drive folder. Keep login sessions, tokens and downloaded papers outside version control.
2. Add a dry-run manifest with subject, year, file ID, checksum and destination. Reject HTML masquerading as a PDF. Resume an interrupted batch without overwriting a different file.
3. Run a 20-file fixture twice. Require zero duplicate uploads, a visible failure list and matching checksums. Keep source files until destination verification succeeds.
