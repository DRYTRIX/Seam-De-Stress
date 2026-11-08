"""SaaS control-plane helpers. Loaded fully only when DEPLOYMENT_MODE=saas;
limit helpers are no-ops in self-hosted mode so call sites can import them
unconditionally."""
