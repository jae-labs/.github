"""Verify OCI Terraform input aliases without invoking Terraform."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'
INPUTS = (
    'OCI_AVAILABILITY_DOMAIN',
    'OCI_COMPARTMENT_OCID',
    'OCI_SSH_AUTHORIZED_KEYS',
    'SSH_INGRESS_CIDR',
    'TAILSCALE_AUTH_KEY',
)
WORKFLOW_STEPS = (
    ('repo-terraform-plan.yml', 'Run Terraform plan and publish sanitized summary', 'if ! terraform'),
    ('repo-terraform-apply.yml', 'Terraform plan/apply', 'plan_file='),
)


class TestTerraformOciInputAliases(unittest.TestCase):
    def assert_aliases(self, filename, step, stop, module):
        source = (WORKFLOWS / filename).read_text(encoding='utf-8')
        run_block = source.split(f'- name: {step}\n', 1)[1].split('run: |\n', 1)[1]
        setup = textwrap.dedent(run_block.split(f'          {stop}', 1)[0])
        checks = (
            'for suffix in "$@"; do\n'
            '  legacy="TF_VAR_${suffix}"; canonical="TF_VAR_${suffix,,}"\n'
            '  if [ "$TF_MODULE_PATH" = oci ]; then\n'
            '    test "${!legacy}" = "${!canonical}"\n'
            '  else\n'
            '    test -z "${!canonical+x}"\n'
            '  fi\n'
            'done\n'
        )
        with tempfile.TemporaryDirectory() as work:
            env = {
                'PATH': os.defpath,
                'RUNNER_TEMP': work,
                'TF_MODULE_PATH': module,
                'OCI_PRIVATE_KEY': 'synthetic-key-fixture',
                'PROVIDER_TOKEN_NAME': 'GITHUB_TOKEN' if module == 'github' else '',
                'PROVIDER_TOKEN': '',
                'GH_TOKEN': 'synthetic-provider-fixture',
                **{f'TF_VAR_{suffix}': f'fixture {i}\nsecond line' for i, suffix in enumerate(INPUTS)},
            }
            subprocess.run(['bash', '-c', setup + checks, 'test', *INPUTS], cwd=work, env=env, check=True)

    def test_keeps_legacy_values_and_exports_exact_oci_aliases(self):
        for workflow in WORKFLOW_STEPS:
            with self.subTest(workflow=workflow[0]):
                self.assert_aliases(*workflow, module='oci')

    def test_other_provider_does_not_receive_oci_aliases(self):
        for workflow in WORKFLOW_STEPS:
            with self.subTest(workflow=workflow[0]):
                self.assert_aliases(*workflow, module='github')
