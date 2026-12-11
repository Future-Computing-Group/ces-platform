"""
Unit tests for the Docker entrypoint module.

Tests the critical configuration conversion functions that determine
which pricing model and execution mode the Java simulation receives.
"""

import copy
import pytest
import json
import os
import sys
from pathlib import Path

# Add docker directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import entrypoint
from entrypoint import (
    _convert_to_json_config,
    _copy_model_snapshot,
    _eval_is_complete,
    _latest_completed_train_model_dir,
    _model_dir_has_actor,
    _round_is_complete,
    _use_direct_json_config,
)


class TestConvertToJsonConfig:
    """Test the legacy flat config to JSON conversion."""

    def test_default_pricing_model_is_ddpg(self):
        """When no pricing model specified, default to DDPG."""
        config = {"topology": "C", "seed": 42}
        result = _convert_to_json_config(config)
        assert result["pricing"]["model"] == "DDPG"

    def test_greedy_pricing_model_is_canonicalized(self):
        """Legacy Greedy input must be canonicalized to Load-Proportional."""
        config = {"pricing_model": "Greedy", "topology": "C", "seed": 42}
        result = _convert_to_json_config(config)
        assert result["pricing"]["model"] == "Load-Proportional"

    def test_lyapunov_pricing_model_preserved(self):
        """Lyapunov pricing model must be preserved."""
        config = {"pricing_model": "Lyapunov", "topology": "C", "seed": 42}
        result = _convert_to_json_config(config)
        assert result["pricing"]["model"] == "Lyapunov"

    def test_stackelberg_pricing_model_preserved(self):
        """Stackelberg pricing model must be preserved."""
        config = {"pricing_model": "Stackelberg", "topology": "C", "seed": 42}
        result = _convert_to_json_config(config)
        assert result["pricing"]["model"] == "Stackelberg"

    def test_nested_pricing_model_fallback(self):
        """If config has nested pricing.model (not flat), still extract correctly."""
        config = {
            "pricing": {"model": "Greedy", "greedy": {"highThreshold": 0.7}},
            "topology": "C",
            "seed": 42,
        }
        result = _convert_to_json_config(config)
        assert result["pricing"]["model"] == "Load-Proportional"

    def test_greedy_thresholds_included(self):
        """Both Greedy thresholds must be present in output."""
        config = {
            "pricing_model": "Greedy",
            "greedy_config": {"highThreshold": 0.8, "lowThreshold": 0.2},
        }
        result = _convert_to_json_config(config)
        assert result["pricing"]["greedy"]["highThreshold"] == 0.8
        assert result["pricing"]["greedy"]["lowThreshold"] == 0.2

    def test_greedy_thresholds_defaults(self):
        """Greedy thresholds should have reasonable defaults when not specified."""
        config = {"pricing_model": "Greedy"}
        result = _convert_to_json_config(config)
        assert result["pricing"]["greedy"]["highThreshold"] == 0.70
        assert result["pricing"]["greedy"]["lowThreshold"] == 0.30

    def test_greedy_price_bounds_pass_through_with_former_floor_default(self):
        """The Load-Proportional price range reaches Java; the minimum defaults to 0.30."""
        config = {
            "pricing_model": "Greedy",
            "greedy_config": {"minimumPrice": 0.0, "maximumPrice": 0.9},
        }
        greedy = _convert_to_json_config(config)["pricing"]["greedy"]
        assert greedy["minimumPrice"] == 0.0
        assert greedy["maximumPrice"] == 0.9
        greedy = _convert_to_json_config({"pricing_model": "Greedy"})["pricing"]["greedy"]
        assert greedy["minimumPrice"] == 0.30
        assert greedy["maximumPrice"] == 1.00

    def test_lyapunov_v_parameter(self):
        """Lyapunov V parameter must be correctly passed through."""
        config = {
            "pricing_model": "Lyapunov",
            "lyapunov_config": {"v": 25.0},
        }
        result = _convert_to_json_config(config)
        assert result["pricing"]["lyapunov"]["v"] == 25.0

    def test_topology_preserved(self):
        """Topology must be correctly passed through."""
        for topo in ["C", "H", "D"]:
            config = {"topology": topo, "seed": 42}
            result = _convert_to_json_config(config)
            assert result["infrastructure"]["topology"] == topo

    def test_heterogeneous_flag(self):
        """Heterogeneous flag must be correctly passed through."""
        config = {"heterogeneous": True}
        result = _convert_to_json_config(config)
        assert result["infrastructure"]["heterogeneous"] is True

    def test_execution_train_mode(self):
        """Train action should set execution.train to True."""
        config = {"action": "train"}
        result = _convert_to_json_config(config)
        assert result["execution"]["train"] is True

    def test_execution_eval_mode(self):
        """Eval action should set execution.train to False."""
        config = {"action": "eval"}
        result = _convert_to_json_config(config)
        assert result["execution"]["train"] is False

    def test_ddpg_defaults_are_left_to_the_simulator(self):
        """Unset DDPG keys are omitted so the simulator's own defaults apply."""
        result = _convert_to_json_config({"topology": "C"})
        assert result["pricing"]["ddpg"] == {}

    def test_ddpg_keys_pass_through_in_both_spellings(self):
        config = {
            "ddpg_config": {"batch_size": 32, "tau": 0.01, "noiseSD": 0.2},
            "ddpg_learning_rate_actor": 0.0005,
        }
        result = _convert_to_json_config(config)
        assert result["pricing"]["ddpg"] == {
            "batchSize": 32,
            "tau": 0.01,
            "noiseSD": 0.2,
            "learningRateActor": 0.0005,
        }

    def test_infrastructure_passthrough(self):
        """Topology nodes/links from infrastructure dict should pass through."""
        config = {
            "infrastructure": {
                "nodes": [{"id": "s1", "x": 10, "y": 20}],
                "links": [{"source": "s1", "target": "s2"}],
                "serverClasses": {"A": {"cores": 10}},
            }
        }
        result = _convert_to_json_config(config)
        assert len(result["infrastructure"]["nodes"]) == 1
        assert len(result["infrastructure"]["links"]) == 1


class TestUseDirectJsonConfig:
    """Test the proper JSON config pass-through."""

    def test_pricing_model_preserved(self):
        """Pricing model must be preserved exactly as-is."""
        for model in ["Greedy", "DDPG", "Lyapunov", "Stackelberg"]:
            config = {
                "version": "1.0",
                "pricing": {"model": model},
                "simulation": {"duration": 60, "seed": 42},
                "infrastructure": {"topology": "C"},
            }
            result = _use_direct_json_config(config)
            expected = "Load-Proportional" if model == "Greedy" else model
            assert (
                result["pricing"]["model"] == expected
            ), f"Pricing model '{model}' was changed to '{result['pricing']['model']}'"

    def test_paths_overridden_to_docker(self):
        """Docker-specific paths must be set correctly."""
        config = {
            "version": "1.0",
            "paths": {"settingsFolder": "/some/other/path"},
            "pricing": {"model": "Greedy"},
        }
        result = _use_direct_json_config(config)
        assert set(result["paths"]) == {"outputFolder", "modelFolder"}
        assert result["paths"]["outputFolder"] == "/tmp/ces/ces_output/"
        assert result["paths"]["modelFolder"] == "/tmp/ces/ces_models/"

    def test_simulation_data_preserved(self):
        """All simulation data (nodes, links, etc.) must be preserved."""
        config = {
            "version": "1.0",
            "simulation": {"duration": 120, "seed": 999},
            "infrastructure": {
                "topology": "H",
                "nodes": [{"id": "s1"}, {"id": "s2"}],
                "links": [{"source": "s1", "target": "s2"}],
                "serverClasses": {"A": {"cores": 20}},
            },
            "pricing": {"model": "Lyapunov", "lyapunov": {"v": 50.0}},
            "applications": [{"name": "App1", "rate": 1.0}],
            "network": {"wan": {"bandwidth": 20, "latency": 0.06}},
        }
        result = _use_direct_json_config(config)

        # Verify all data preserved
        assert result["simulation"]["duration"] == 120
        assert result["simulation"]["seed"] == 999
        assert result["infrastructure"]["topology"] == "H"
        assert len(result["infrastructure"]["nodes"]) == 2
        assert len(result["infrastructure"]["links"]) == 1
        assert result["pricing"]["model"] == "Lyapunov"
        assert result["pricing"]["lyapunov"]["v"] == 50.0
        assert len(result["applications"]) == 1
        assert result["network"]["wan"]["bandwidth"] == 20

    def test_greedy_config_complete(self):
        """Full Load-Proportional config with both thresholds must be preserved."""
        config = {
            "version": "1.0",
            "pricing": {
                "model": "Greedy",
                "greedy": {"lowThreshold": 0.25, "highThreshold": 0.85},
            },
        }
        result = _use_direct_json_config(config)
        assert result["pricing"]["model"] == "Load-Proportional"
        assert result["pricing"]["greedy"]["lowThreshold"] == 0.25
        assert result["pricing"]["greedy"]["highThreshold"] == 0.85


class TestPricingModelEndToEnd:
    """
    Integration tests verifying the full config flow for each pricing model.

    These simulate what actually happens in the Docker container when
    CES_CONFIG_JSON is set with a proper JSON config from ConfigAdapter.
    """

    def _make_proper_config(self, model, **extra_pricing):
        """Create a proper JSON config as ConfigAdapter.to_json_for_java would."""
        return {
            "version": "1.0",
            "simulation": {"duration": 60, "seed": 42},
            "infrastructure": {
                "topology": "C",
                "serverCount": 20,
                "heterogeneous": False,
                "deviceCount": 1000,
            },
            "pricing": {
                "model": model,
                "ddpg": {"randomDecisionSteps": 1, "batchSize": 64},
                "greedy": {"lowThreshold": 0.30, "highThreshold": 0.70},
                "lyapunov": {"v": 10.0},
                **extra_pricing,
            },
            "execution": {"mode": "both", "train": True},
            "paths": {
                "settingsFolder": "/tmp/ces/ces_settings/",
                "outputFolder": "/tmp/ces/ces_output/",
            },
        }

    def test_greedy_config_maps_to_load_proportional(self):
        """A legacy Greedy config must flow through to Java as Load-Proportional."""
        config = self._make_proper_config("Greedy")

        assert entrypoint._is_structured_config(config)

        result = _use_direct_json_config(config)
        assert (
            result["pricing"]["model"] == "Load-Proportional"
        ), f"CRITICAL: Greedy was changed to {result['pricing']['model']}!"

    def test_lyapunov_config_stays_lyapunov(self):
        """A Lyapunov config must stay Lyapunov."""
        config = self._make_proper_config("Lyapunov")
        result = _use_direct_json_config(config)
        assert result["pricing"]["model"] == "Lyapunov"

    def test_stackelberg_config_stays_stackelberg(self):
        """A Stackelberg config must stay Stackelberg."""
        config = self._make_proper_config("Stackelberg")
        result = _use_direct_json_config(config)
        assert result["pricing"]["model"] == "Stackelberg"

    def test_ddpg_config_stays_ddpg(self):
        """Verify DDPG still works correctly."""
        config = self._make_proper_config("DDPG")
        result = _use_direct_json_config(config)
        assert result["pricing"]["model"] == "DDPG"


class TestDdpgResumeAndEval:
    """Regression tests for DDPG checkpoint selection in JSON mode."""

    def _make_config(self, tmp_path, model="DDPG", mode="both", iterations=3):
        return {
            "version": "1.0",
            "simulation": {"duration": 60, "seed": 42},
            "infrastructure": {"topology": "C", "serverCount": 1, "deviceCount": 1000},
            "pricing": {"model": model, "ddpg": {"randomDecisionSteps": 10}},
            "execution": {
                "mode": mode,
                "train": mode in ("train", "both"),
                "iterations": iterations,
            },
            "paths": {
                "settingsFolder": str(tmp_path / "settings") + "/",
                "outputFolder": str(tmp_path / "outputs") + "/",
                "modelFolder": str(tmp_path / "models") + "/",
            },
        }

    def _write_ddpg_state(self, model_base, model_source_dir="checkpoint_next"):
        state_dir = Path(model_base) / model_source_dir / "scenario_TEST" / "server-0"
        state_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "actor.zip",
            "critic.zip",
            "actor_target.zip",
            "critic_target.zip",
            "experience_replay.ser",
            "noise_coeff.dat",
        ):
            (state_dir / name).write_text(name)

    def _seal_ddpg_state(self, checkpoint_dir, round_no=1, **extra):
        checkpoint_dir = Path(checkpoint_dir)
        records = entrypoint._checkpoint_state_file_records(checkpoint_dir)
        entrypoint._write_checkpoint_metadata(
            checkpoint_dir,
            {
                **extra,
                "schema_version": "2.0",
                "status": "completed",
                "generation_id": f"test-generation-{round_no}",
                "last_completed_round": round_no,
                "scenario_name": "scenario_TEST",
                "state_files": records,
                "state_sha256": entrypoint._checkpoint_state_digest(records),
            },
        )

    def test_latest_completed_train_model_dir_requires_results_and_actor(
        self, tmp_path
    ):
        output_base = str(tmp_path / "outputs") + "/"
        model_base = str(tmp_path / "models") + "/"

        out_round_1 = (
            tmp_path
            / "outputs"
            / "train_round_001"
            / "timestamp"
            / "Pricelogs_scenario"
        )
        out_round_1.mkdir(parents=True)
        (out_round_1.parent / "Sequential_simulation.csv").write_text("ok")
        (out_round_1 / "server-0_log.csv").write_text("time,price\n0,1.0\n3600,1.0\n")
        (tmp_path / "models" / "train_round_001" / "server-0").mkdir(parents=True)
        (tmp_path / "models" / "train_round_001" / "server-0" / "actor.zip").write_text(
            "actor1"
        )

        out_round_3 = (
            tmp_path
            / "outputs"
            / "train_round_003"
            / "timestamp"
            / "Pricelogs_scenario"
        )
        out_round_3.mkdir(parents=True)
        (out_round_3.parent / "Sequential_simulation.csv").write_text("ok")
        (out_round_3 / "server-0_log.csv").write_text("time,price\n0,1.0\n3600,1.0\n")
        (tmp_path / "models" / "train_round_003" / "server-0").mkdir(parents=True)
        (tmp_path / "models" / "train_round_003" / "server-0" / "actor.zip").write_text(
            "actor3"
        )

        latest = _latest_completed_train_model_dir(model_base, output_base, 3)

        assert latest == Path(model_base) / "train_round_003"

    def test_round_is_incomplete_when_terminal_sim_time_not_reached(self, tmp_path):
        output_base = str(tmp_path / "outputs") + "/"
        round_dir = (
            tmp_path
            / "outputs"
            / "train_round_001"
            / "timestamp"
            / "Pricelogs_scenario"
        )
        round_dir.mkdir(parents=True)
        (round_dir.parent / "Sequential_simulation.csv").write_text("ok")
        (round_dir / "server-0_log.csv").write_text("time,price\n0,1.0\n3300,1.0\n")

        assert not _round_is_complete(
            str(tmp_path / "models") + "/",
            output_base,
            "train_round_001",
            expected_terminal_sim_time_s=3600.0,
            expected_price_logs=1,
        )

    def test_round_is_complete_without_price_logs_when_logs_are_optional(
        self, tmp_path
    ):
        output_base = str(tmp_path / "outputs") + "/"
        round_dir = tmp_path / "outputs" / "train_round_001" / "timestamp"
        round_dir.mkdir(parents=True)
        (round_dir / "Sequential_simulation.csv").write_text("ok")

        assert _round_is_complete(
            str(tmp_path / "models") + "/",
            output_base,
            "train_round_001",
            expected_terminal_sim_time_s=3600.0,
            expected_price_logs=0,
        )

    def test_copy_model_snapshot_replaces_destination(self, tmp_path):
        src = tmp_path / "checkpoint"
        dst = tmp_path / "train_round_001"
        (src / "server-0").mkdir(parents=True)
        (src / "server-0" / "actor.zip").write_text("new")
        (dst / "server-0").mkdir(parents=True)
        (dst / "server-0" / "actor.zip").write_text("old")

        _copy_model_snapshot(src, dst)

        assert _model_dir_has_actor(dst)
        assert (dst / "server-0" / "actor.zip").read_text() == "new"

    @pytest.mark.parametrize("model", ["DDPG", "FIXED"])
    def test_unknown_execution_mode_fails_before_java(
        self, tmp_path, monkeypatch, capsys, model
    ):
        config = self._make_config(tmp_path, model=model, mode="training")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(
            entrypoint, "_run_java", lambda args: pytest.fail("Java should not run")
        )

        assert entrypoint._run_json_config_mode(config) == 2
        assert "'training'" in capsys.readouterr().err

    def test_ddpg_eval_fails_before_java_when_no_actor_exists(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(
            entrypoint, "_run_java", lambda args: pytest.fail("Java should not run")
        )

        assert entrypoint._run_json_config_mode(config) == 1

    def test_ddpg_eval_loads_checkpoint_and_disables_random_warmup(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        seen_configs = []

        def fake_run_java(args):
            config_path = Path(args[-1])
            seen_configs.append(json.loads(config_path.read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen_configs[0]["execution"]["train"] is False
        assert seen_configs[0]["pricing"]["ddpg"]["randomDecisionSteps"] == 0
        assert seen_configs[0]["paths"]["modelFolder"].endswith("/checkpoint/")
        assert seen_configs[0]["paths"]["outputFolder"].endswith("/eval_final/")

    def test_ddpg_checkpoint_evidence_accepts_flat_server_dirs_with_metadata(
        self, tmp_path
    ):
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        for name in (
            "actor.zip",
            "critic.zip",
            "actor_target.zip",
            "critic_target.zip",
            "experience_replay.ser",
            "noise_coeff.dat",
        ):
            (checkpoint / name).write_text(name)
        checkpoint_root = tmp_path / "models" / "checkpoint"
        self._seal_ddpg_state(checkpoint_root)

        evidence = entrypoint._ddpg_checkpoint_evidence(
            tmp_path / "models" / "checkpoint"
        )

        assert evidence["scenario_count"] == 1
        assert evidence["server_dir_count"] == 1
        assert evidence["complete_server_dir_count"] == 1
        assert (
            entrypoint._checkpoint_state_is_complete(
                checkpoint_root, require_manifest=True, expected_round=1
            )
            is True
        )

    def test_checkpoint_manifest_rejects_corrupted_state(self, tmp_path):
        self._write_ddpg_state(tmp_path / "models", "checkpoint")
        checkpoint_root = tmp_path / "models" / "checkpoint"
        self._seal_ddpg_state(checkpoint_root, round_no=4)
        assert entrypoint._validate_checkpoint_manifest(
            checkpoint_root, expected_round=4
        )

        (checkpoint_root / "scenario_TEST" / "server-0" / "actor.zip").write_text(
            "corrupt"
        )

        assert not entrypoint._validate_checkpoint_manifest(
            checkpoint_root, expected_round=4
        )
        assert not entrypoint._checkpoint_state_is_complete(
            checkpoint_root, require_manifest=True, expected_round=4
        )

    def test_checkpoint_metadata_is_complete_json_after_atomic_write(self, tmp_path):
        checkpoint_root = tmp_path / "models" / "checkpoint"
        checkpoint_root.mkdir(parents=True)
        entrypoint._write_checkpoint_metadata(
            checkpoint_root,
            {"schema_version": "2.0", "generation_id": "g", "status": "completed"},
        )

        assert (
            json.loads((checkpoint_root / "checkpoint_metadata.json").read_text())[
                "generation_id"
            ]
            == "g"
        )
        assert not list(checkpoint_root.glob(".checkpoint_metadata.json.tmp-*"))

    def test_ddpg_eval_loads_from_root_model_folder_when_checkpoint_missing(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        root_model_agent_dir = tmp_path / "models" / "scenario_TEST" / "server-0"
        root_model_agent_dir.mkdir(parents=True)
        (root_model_agent_dir / "actor.zip").write_text("actor")
        seen_configs = []

        def fake_run_java(args):
            config_path = Path(args[-1])
            seen_configs.append(json.loads(config_path.read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen_configs[0]["execution"]["train"] is False
        assert seen_configs[0]["pricing"]["ddpg"]["randomDecisionSteps"] == 0
        # When model_src is "", modelFolder should resolve directly to the base model path (with trailing slash)
        expected_folder = str(tmp_path / "models").replace("\\", "/") + "/"
        assert seen_configs[0]["paths"]["modelFolder"] == expected_folder
        assert seen_configs[0]["paths"]["outputFolder"].endswith("/eval_final/")

    def test_non_rl_both_runs_eval_only(self, tmp_path, monkeypatch):
        config = self._make_config(tmp_path, model="Greedy", mode="both")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        seen_configs = []

        def fake_run_java(args):
            config_path = Path(args[-1])
            seen_configs.append(json.loads(config_path.read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)

        assert entrypoint._run_json_config_mode(config) == 0
        assert len(seen_configs) == 1
        assert seen_configs[0]["execution"]["train"] is False
        assert seen_configs[0]["pricing"]["model"] == "Greedy"
        assert seen_configs[0]["paths"]["outputFolder"].endswith("/eval_final/")

    def test_non_rl_and_ddpg_share_explicit_evaluation_seed_contract(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, model="Greedy", mode="eval")
        config["simulation"]["evaluationSeed"] = 777
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        observed_seeds = []

        def fake_run_json_stage(
            round_cfg,
            java_opts,
            train,
            run_seed,
            stage_dir,
            stage_label,
            model_source_dir,
        ):
            observed_seeds.append(run_seed)
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)

        assert entrypoint._run_json_config_mode(config) == 0
        assert observed_seeds == [777]

    def test_eval_is_complete_requires_recorded_completion(self, tmp_path):
        output_base = str(tmp_path / "outputs") + "/"
        eval_dir = tmp_path / "outputs" / "eval_final" / "timestamp"
        eval_dir.mkdir(parents=True)
        expected = {"seed": 142, "config_sha256": "abc"}
        assert not _eval_is_complete(output_base, expected)

        (eval_dir / "Sequential_simulation.csv").write_text("done")
        assert not _eval_is_complete(output_base, expected)

        entrypoint._write_round_output_metadata(
            output_base, "eval_final", {"status": "completed", **expected}
        )
        assert _eval_is_complete(output_base, expected)
        assert not _eval_is_complete(output_base, {**expected, "seed": 143})

    def test_completed_evaluation_is_skipped_only_for_the_same_run(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            entrypoint, "_use_direct_json_config", lambda cfg: copy.deepcopy(cfg)
        )
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        runs = []

        def fake_run_java(args):
            cfg = json.loads(Path(args[-1]).read_text())
            runs.append(cfg["simulation"]["seed"])
            out = Path(cfg["paths"]["outputFolder"]) / "timestamp"
            out.mkdir(parents=True, exist_ok=True)
            (out / "Sequential_simulation.csv").write_text("done")
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)

        config = self._make_config(tmp_path, mode="eval")
        assert entrypoint._run_json_config_mode(config) == 0
        assert entrypoint._run_json_config_mode(config) == 0
        assert runs == [142]

        config["simulation"]["evaluationSeed"] = 500
        assert entrypoint._run_json_config_mode(config) == 0
        assert runs == [142, 500]

    def test_ddpg_train_disables_savelog_and_cleans_up_files(
        self, tmp_path, monkeypatch
    ):
        output_base = tmp_path / "outputs"
        model_base = tmp_path / "models"

        config = self._make_config(tmp_path, mode="train", iterations=2)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)

        checkpoint = model_base / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")

        seen_configs = []

        def fake_run_json_stage(
            round_cfg,
            java_opts,
            train,
            run_seed,
            stage_dir,
            stage_label,
            model_source_dir,
        ):
            seen_configs.append(round_cfg)
            self._write_ddpg_state(model_base, model_source_dir)
            round_out = output_base / stage_dir / "timestamp"
            round_out.mkdir(parents=True, exist_ok=True)
            (round_out / "Sequential_simulation.csv").write_text("csv_content")
            (round_out / "Sequential_simulation.txt").write_text("txt_content")
            (round_out / "stress_test_metrics.csv").write_text("metrics")

            pricelogs_dir = round_out / "Pricelogs_scenario"
            pricelogs_dir.mkdir()
            (pricelogs_dir / "server-0_log.csv").write_text(
                "time,price\n0,1.0\n3600,1.0\n"
            )
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0

        assert len(seen_configs) == 2
        for r_cfg in seen_configs:
            assert r_cfg["logging"]["saveLog"] is False
            assert r_cfg["logging"]["deepLogging"] is False

        for round_no in (1, 2):
            round_dir = output_base / f"train_round_{round_no:03d}" / "timestamp"
            assert (round_dir / "Sequential_simulation.csv").exists()
            assert (round_dir / "Pricelogs_scenario" / "server-0_log.csv").exists()
            assert (
                output_base / f"train_round_{round_no:03d}" / "round_metadata.json"
            ).exists()
            assert not (round_dir / "Sequential_simulation.txt").exists()
            assert not (round_dir / "stress_test_metrics.csv").exists()

        round_2_meta = json.loads(
            (output_base / "train_round_002" / "round_metadata.json").read_text()
        )
        assert round_2_meta["last_completed_round"] == 2
        assert round_2_meta["safe_resume_round"] == 3
        assert round_2_meta["safe_resume_source"] == "checkpoint_last_complete"
        assert round_2_meta["checkpoint_complete"] is True

    def test_ddpg_train_keeps_savelog_for_round_100(self, tmp_path, monkeypatch):
        config = self._make_config(tmp_path, mode="train", iterations=100)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)

        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")

        seen = {}

        def fake_run_json_stage(
            round_cfg,
            java_opts,
            train,
            run_seed,
            stage_dir,
            stage_label,
            model_source_dir,
        ):
            seen[stage_dir] = round_cfg["logging"]["saveLog"]
            self._write_ddpg_state(tmp_path / "models", model_source_dir)
            round_out = tmp_path / "outputs" / stage_dir / "timestamp"
            round_out.mkdir(parents=True, exist_ok=True)
            (round_out / "Sequential_simulation.csv").write_text("done")
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen["train_round_001"] is False
        assert seen["train_round_099"] is False
        assert seen["train_round_100"] is True

    def test_ddpg_train_honors_explicit_resume_start_round(self, tmp_path, monkeypatch):
        config = self._make_config(tmp_path, mode="train", iterations=4)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setenv("CES_RESUME_START_ROUND", "3")

        digest = entrypoint._config_digest(config)
        self._write_ddpg_state(tmp_path / "models", "checkpoint")
        self._seal_ddpg_state(
            tmp_path / "models" / "checkpoint",
            round_no=2,
            seed=43,
            config_sha256=digest,
        )

        for round_no in (1, 2):
            entrypoint._write_round_output_metadata(
                str(tmp_path / "outputs") + "/",
                f"train_round_{round_no:03d}",
                {"seed": 41 + round_no, "config_sha256": digest},
            )
            base = (
                tmp_path
                / "outputs"
                / f"train_round_{round_no:03d}"
                / "timestamp"
                / "Pricelogs_scenario"
            )
            base.mkdir(parents=True, exist_ok=True)
            (base.parent / "Sequential_simulation.csv").write_text("done")
            (base / "server-0_log.csv").write_text("time,price\n0,1.0\n3600,1.0\n")

        started = []

        def fake_run_json_stage(
            round_cfg,
            java_opts,
            train,
            run_seed,
            stage_dir,
            stage_label,
            model_source_dir,
        ):
            started.append(stage_dir)
            self._write_ddpg_state(tmp_path / "models", model_source_dir)
            round_out = (
                tmp_path / "outputs" / stage_dir / "timestamp" / "Pricelogs_scenario"
            )
            round_out.mkdir(parents=True, exist_ok=True)
            (round_out.parent / "Sequential_simulation.csv").write_text("done")
            (round_out / "server-0_log.csv").write_text("time,price\n0,1.0\n3600,1.0\n")
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0
        assert started == ["train_round_003", "train_round_004"]

    def _capture_java(self, monkeypatch):
        seen = []

        def fake_run_java(args):
            seen.append(json.loads(Path(args[-1]).read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)
        return seen

    def test_structured_config_without_pricing_model_is_used_directly(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        del config["pricing"]["model"]
        config["simulation"]["duration"] = 5
        config["infrastructure"]["topology"] = "D"
        monkeypatch.setattr(entrypoint, "CONTAINER_DATA_ROOT", str(tmp_path))
        checkpoint = tmp_path / "ces_models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        seen = self._capture_java(monkeypatch)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen[0]["simulation"]["duration"] == 5
        assert seen[0]["infrastructure"]["topology"] == "D"
        assert seen[0]["pricing"]["model"] == "DDPG"

    def test_execution_train_false_without_mode_runs_evaluation_only(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path)
        config["execution"] = {"train": False, "iterations": 3}
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        seen = self._capture_java(monkeypatch)

        assert entrypoint._run_json_config_mode(config) == 0
        assert [cfg["execution"]["train"] for cfg in seen] == [False]

    def test_explicit_mode_takes_precedence_over_execution_train(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        config["execution"]["train"] = True
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        seen = self._capture_java(monkeypatch)

        assert entrypoint._run_json_config_mode(config) == 0
        assert [cfg["execution"]["train"] for cfg in seen] == [False]

    def test_flat_legacy_config_is_still_converted(self):
        assert not entrypoint._is_structured_config(
            {"topology": "C", "pricing_model": "DDPG", "seed": 1}
        )

    def _fake_training_stage(self, tmp_path, seen):
        def fake_run_json_stage(
            round_cfg,
            java_opts,
            train,
            run_seed,
            stage_dir,
            stage_label,
            model_source_dir,
        ):
            seen.append((stage_dir, round_cfg, run_seed))
            self._write_ddpg_state(tmp_path / "models", model_source_dir)
            round_out = tmp_path / "outputs" / stage_dir / "timestamp"
            round_out.mkdir(parents=True, exist_ok=True)
            (round_out / "Sequential_simulation.csv").write_text("done")
            return 0

        return fake_run_json_stage

    def test_parallel_simulation_csv_completes_a_training_round(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="train", iterations=1)
        config["simulation"]["parallelSimulation"] = True
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)

        def fake_run_json_stage(
            round_cfg, java_opts, train, run_seed, stage_dir, stage_label, model_source_dir
        ):
            self._write_ddpg_state(tmp_path / "models", model_source_dir)
            round_out = tmp_path / "outputs" / stage_dir / "timestamp"
            round_out.mkdir(parents=True, exist_ok=True)
            (round_out / "Parallel_simulation_1.csv").write_text("done")
            (round_out / "Parallel_simulation_1.txt").write_text("log")
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0
        round_dir = tmp_path / "outputs" / "train_round_001" / "timestamp"
        assert (round_dir / "Parallel_simulation_1.csv").exists()
        assert not (round_dir / "Parallel_simulation_1.txt").exists()

    def test_auxiliary_parallel_csv_does_not_complete_a_round(self, tmp_path):
        round_out = tmp_path / "outputs" / "train_round_001" / "timestamp"
        round_out.mkdir(parents=True)
        (round_out / "Parallel_simulation_1_providers.csv").write_text("x")
        assert not _round_is_complete(
            str(tmp_path / "models") + "/",
            str(tmp_path / "outputs") + "/",
            "train_round_001",
        )

    def test_resume_does_not_count_rounds_of_another_configuration(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)
        seen = []
        monkeypatch.setattr(
            entrypoint, "_run_json_stage", self._fake_training_stage(tmp_path, seen)
        )
        first = self._make_config(tmp_path, mode="train", iterations=2)
        assert entrypoint._run_json_config_mode(first) == 0
        assert [stage for stage, _, _ in seen] == ["train_round_001", "train_round_002"]

        for change in (
            lambda cfg: cfg["simulation"].update(seed=43),
            lambda cfg: cfg["pricing"]["ddpg"].update(batchSize=32),
        ):
            seen.clear()
            other = self._make_config(tmp_path, mode="train", iterations=2)
            change(other)
            assert entrypoint._run_json_config_mode(other) == 0
            assert [stage for stage, _, _ in seen] == [
                "train_round_001",
                "train_round_002",
            ]

    def test_resume_skips_rounds_of_the_same_configuration(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)
        seen = []
        monkeypatch.setattr(
            entrypoint, "_run_json_stage", self._fake_training_stage(tmp_path, seen)
        )
        assert (
            entrypoint._run_json_config_mode(
                self._make_config(tmp_path, mode="train", iterations=2)
            )
            == 0
        )
        seen.clear()
        assert (
            entrypoint._run_json_config_mode(
                self._make_config(tmp_path, mode="train", iterations=3)
            )
            == 0
        )
        assert [(stage, seed) for stage, _, seed in seen] == [("train_round_003", 44)]

    @pytest.mark.parametrize("evaluation_seed", [None, 142, 42])
    def test_evaluation_seed_inside_training_seeds_is_refused(
        self, tmp_path, monkeypatch, evaluation_seed
    ):
        # 150 rounds train on seeds 42..191; the default evaluation seed is 142.
        config = self._make_config(tmp_path, mode="both", iterations=150)
        if evaluation_seed is not None:
            config["simulation"]["evaluationSeed"] = evaluation_seed
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(
            entrypoint,
            "_run_json_stage",
            lambda *args, **kwargs: pytest.fail("no stage should run"),
        )

        assert entrypoint._run_json_config_mode(config) == 2

    def test_training_and_evaluation_seeds_are_recorded(self, tmp_path, monkeypatch):
        config = self._make_config(tmp_path, mode="both", iterations=2)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)
        seen = []
        training_stage = self._fake_training_stage(tmp_path, seen)

        def fake_run_json_stage(*args, **kwargs):
            if kwargs["stage_dir"] == "eval_final":
                return 0
            return training_stage(*args, **kwargs)

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)

        assert entrypoint._run_json_config_mode(config) == 0
        outputs = tmp_path / "outputs"
        round_meta = json.loads(
            (outputs / "train_round_002" / "round_metadata.json").read_text()
        )
        eval_meta = json.loads((outputs / "eval_final" / "round_metadata.json").read_text())
        for meta in (round_meta, eval_meta):
            assert meta["training_seed_range"] == [42, 43]
            assert meta["evaluation_seed"] == 142

    def test_eval_only_refuses_a_model_trained_on_the_evaluation_seed(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        self._write_ddpg_state(tmp_path / "models", "checkpoint")
        self._seal_ddpg_state(
            tmp_path / "models" / "checkpoint",
            round_no=150,
            training_seed_range=[42, 191],
        )
        monkeypatch.setattr(
            entrypoint, "_run_java", lambda args: pytest.fail("Java should not run")
        )

        assert entrypoint._run_json_config_mode(config) == 2

    def test_ddpg_training_schedule_is_configurable_and_recorded(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="train", iterations=3)
        config["pricing"]["ddpg"].update(
            {
                "warmupRounds": 2,
                "postWarmupRandomDecisionSteps": 3,
                "trainingPriceLogRounds": [2],
            }
        )
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        seen = []
        monkeypatch.setattr(
            entrypoint, "_run_json_stage", self._fake_training_stage(tmp_path, seen)
        )
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0
        steps = [cfg["pricing"]["ddpg"]["randomDecisionSteps"] for _, cfg, _ in seen]
        logs = [cfg["logging"]["saveLog"] for _, cfg, _ in seen]
        assert steps == [10, 10, 3]
        assert logs == [False, True, False]
        recorded = [
            json.loads(
                (tmp_path / "outputs" / stage / "round_metadata.json").read_text()
            )
            for stage, _, _ in seen
        ]
        assert [m["random_decision_steps"] for m in recorded] == [10, 10, 3]
        assert [m["save_training_logs"] for m in recorded] == [False, True, False]
        assert recorded[0]["warmup_rounds"] == 2

    def test_ddpg_training_schedule_defaults_are_unchanged(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="train", iterations=5)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        seen = []
        monkeypatch.setattr(
            entrypoint, "_run_json_stage", self._fake_training_stage(tmp_path, seen)
        )
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)

        assert entrypoint._run_json_config_mode(config) == 0
        steps = [cfg["pricing"]["ddpg"]["randomDecisionSteps"] for _, cfg, _ in seen]
        assert steps == [10, 10, 10, 10, 1]

    @pytest.mark.parametrize(
        "key,value",
        [
            ("warmupRounds", -1),
            ("postWarmupRandomDecisionSteps", 1.5),
            ("trainingPriceLogRounds", [0]),
            ("trainingPriceLogRounds", 100),
        ],
    )
    def test_invalid_ddpg_training_schedule_fails_before_java(
        self, tmp_path, monkeypatch, key, value
    ):
        config = self._make_config(tmp_path, mode="train", iterations=2)
        config["pricing"]["ddpg"][key] = value
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(
            entrypoint, "_run_java", lambda args: pytest.fail("Java should not run")
        )

        assert entrypoint._run_json_config_mode(config) == 2

    def test_training_schedule_keys_are_not_passed_to_java(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="train", iterations=1)
        config["pricing"]["ddpg"]["warmupRounds"] = 2
        config["pricing"]["ddpg"]["postWarmupRandomDecisionSteps"] = 1
        config["pricing"]["ddpg"]["trainingPriceLogRounds"] = [1]
        seen = []

        def fake_run_java(args):
            seen.append(json.loads(Path(args[-1]).read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)
        assert (
            entrypoint._run_json_stage(
                config,
                [],
                train=True,
                run_seed=1,
                stage_dir="train_round_001",
                stage_label="training",
            )
            == 0
        )
        assert set(seen[0]["pricing"]["ddpg"]) == {"randomDecisionSteps"}

    def test_extending_training_rounds_reruns_eval_final(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            entrypoint, "_use_direct_json_config", lambda cfg: copy.deepcopy(cfg)
        )
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)
        seen = []
        training_stage = self._fake_training_stage(tmp_path, seen)
        eval_runs = []

        def fake_run_json_stage(*args, **kwargs):
            if kwargs["stage_dir"] == "eval_final":
                eval_runs.append(kwargs["run_seed"])
                out = tmp_path / "outputs" / "eval_final" / "timestamp"
                out.mkdir(parents=True, exist_ok=True)
                (out / "Sequential_simulation.csv").write_text("done")
                return 0
            return training_stage(*args, **kwargs)

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)

        assert (
            entrypoint._run_json_config_mode(
                self._make_config(tmp_path, mode="both", iterations=2)
            )
            == 0
        )
        assert eval_runs == [142]

        # Re-running with the same round count skips eval_final.
        assert (
            entrypoint._run_json_config_mode(
                self._make_config(tmp_path, mode="both", iterations=2)
            )
            == 0
        )
        assert eval_runs == [142]

        # Extending to 3 rounds updates checkpoint metadata and must re-run eval_final.
        assert (
            entrypoint._run_json_config_mode(
                self._make_config(tmp_path, mode="both", iterations=3)
            )
            == 0
        )
        assert eval_runs == [142, 142]

    def test_fixed_pricing_train_mode_runs_eval_only(self, tmp_path, monkeypatch):
        config = self._make_config(tmp_path, model="Fixed", mode="train")
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        seen = []

        def fake_run_json_stage(*args, **kwargs):
            seen.append((kwargs["stage_dir"], kwargs["train"]))
            return 0

        monkeypatch.setattr(entrypoint, "_run_json_stage", fake_run_json_stage)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen == [("eval_final", False)]

    def test_ddpg_train_only_allows_more_than_100_rounds_without_explicit_eval_seed(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="train", iterations=105)
        monkeypatch.setattr(entrypoint, "_use_direct_json_config", lambda cfg: cfg)
        monkeypatch.setattr(entrypoint, "_copy_model_snapshot", lambda src, dst: None)
        seen = []
        monkeypatch.setattr(
            entrypoint, "_run_json_stage", self._fake_training_stage(tmp_path, seen)
        )

        assert entrypoint._run_json_config_mode(config) == 0
        assert len(seen) == 105

    def test_null_mode_and_omitted_ddpg_section_apply_defaults(
        self, tmp_path, monkeypatch
    ):
        config = self._make_config(tmp_path, mode="eval")
        config["execution"] = {"train": False, "mode": None}
        config["pricing"].pop("ddpg", None)
        monkeypatch.setattr(
            entrypoint, "_use_direct_json_config", lambda cfg: copy.deepcopy(cfg)
        )
        checkpoint = tmp_path / "models" / "checkpoint" / "server-0"
        checkpoint.mkdir(parents=True)
        (checkpoint / "actor.zip").write_text("actor")
        seen_configs = []

        def fake_run_java(args):
            seen_configs.append(json.loads(Path(args[-1]).read_text()))
            return 0

        monkeypatch.setattr(entrypoint, "_run_java", fake_run_java)

        assert entrypoint._run_json_config_mode(config) == 0
        assert seen_configs[0]["execution"]["train"] is False
        assert seen_configs[0]["pricing"]["ddpg"]["randomDecisionSteps"] == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


@pytest.mark.parametrize("source", ["missing", "invalid-json", "missing-file"])
def test_entrypoint_fails_before_java_for_invalid_config(source, tmp_path):
    import subprocess

    env = os.environ.copy()
    env.pop("CES_CONFIG_FILE", None)
    env.pop("CES_CONFIG_JSON", None)
    if source == "invalid-json":
        env["CES_CONFIG_JSON"] = "[]"
    elif source == "missing-file":
        env["CES_CONFIG_FILE"] = str(tmp_path / "missing.json")
        env["CES_CONFIG_JSON"] = "{}"

    result = subprocess.run(
        [sys.executable, entrypoint.__file__],
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 2
    assert "CES configuration error:" in result.stderr
    assert "CES_FINISHED_2" in result.stdout


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("DDPG", "DDPG"),
        ("Stackelberg", "Stackelberg"),
        ("LYAPUNOV", "Lyapunov"),
        ("Greedy", "Load-Proportional"),
        ("LOAD_PROPORTIONAL", "Load-Proportional"),
        ("Fixed", "Fixed"),
        ("FIXED_PRICE", "Fixed"),
    ],
)
def test_accepted_pricing_models_are_canonicalized(raw, expected):
    assert entrypoint._canonicalize_pricing_model(raw) == expected


@pytest.mark.parametrize("raw", ["STANDARD_STACKELBERG", "Standard Stackelberg", "LYAPUNOVV", "Stakelberg"])
def test_unknown_pricing_models_are_rejected(raw):
    with pytest.raises(ValueError, match="pricing model"):
        entrypoint._canonicalize_pricing_model(raw)


def test_entrypoint_fails_before_java_for_unknown_pricing_model():
    import subprocess

    env = os.environ.copy()
    env.pop("CES_CONFIG_FILE", None)
    env["CES_CONFIG_JSON"] = json.dumps({"pricing": {"model": "STANDARD_STACKELBERG"}})

    result = subprocess.run(
        [sys.executable, entrypoint.__file__],
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 2
    assert "CES configuration error:" in result.stderr
    assert "STANDARD_STACKELBERG" in result.stderr
    assert "CES_FINISHED_2" in result.stdout
