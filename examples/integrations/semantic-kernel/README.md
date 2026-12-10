# Semantic Kernel community interoperability example

ARDGuard selects the lower-ranked MCP candidate when the first candidate lacks
a required credential. Only the selected candidate is connected. Before
invoking it, the application compares the advertised tool descriptor and the
requested operation with an existing approval.

This example uses the real Semantic Kernel Python MCP plugin and fake local
sessions. See the [shared decision table and run commands](../README.md).
