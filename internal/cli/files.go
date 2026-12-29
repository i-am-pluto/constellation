package cli

// filesHelp is a small context repo that passes `check`: each file is its name, then its text indented by four.
const filesHelp = `The context repo is markdown with YAML frontmatter, one file per thing. A minimal one:

workspace.yml
    repos:
      orders: { path: ../orders }
    connectors:
      opensearch: { url: "http://opensearch:9200" }

apps/orders.md
    ---
    name: orders
    repo: orders
    description: Accepts customer orders
    owners: [checkout-team]
    links:
      - { to: payments, via: HTTP POST /v1/charges }
    connections:
      - role: logs
        connector: opensearch
        info: { index: "orders-*" }
        auth: env:OPENSEARCH_TOKEN
        read_only_commands: ["GET /orders-*/_search"]
    ---
    Free text about the app.

apps/payments.md
    ---
    name: payments
    ---

The file name is the app's name. A link is written in the caller's file; a connection needs role and connector.
"auth" names an environment variable: never write a secret. "cstl roles" lists the roles, "cstl check" what is wrong.
`
