package fi.oulu.fcg.ces.helpers;

import org.apache.commons.cli.DefaultParser;
import org.apache.commons.cli.CommandLine;
import org.apache.commons.cli.Options;
import org.apache.commons.cli.Option;
import org.apache.commons.cli.HelpFormatter;
import org.apache.commons.cli.ParseException;

import fi.oulu.fcg.ces.CesSimulationParameters;

/**
 * Implements a command-line argument parser. Options and corresponding values
 * are parsed
 * from a String array that contains all the command-line arguments given to the
 * program.
 * The parsed option values are saved into the {@link CesSimulationParameters}
 * class,
 * through which the other classes in the simulation can access them.
 * 
 * @author Henna Kokkonen
 *
 */
public class ArgumentParser {

        protected DefaultParser parser;
        protected HelpFormatter formatter;
        protected Options options;
        protected Options helpOptions;
        protected String helpmsg;
        protected String configPath;

        public ArgumentParser() {
                this.parser = new DefaultParser();
                this.formatter = new HelpFormatter();
                getOptions();
                this.helpOptions = new Options();
                helpOptions.addOption(Option.builder("h").longOpt("help").hasArg(false).build());
                this.helpmsg = "mvn -q exec:java -Dexec.mainClass=\"fi.oulu.fcg.ces.Main\" "
                                + "-Dexec.args=\"-i <setting_folder> -o <output_folder> -m <model_folder> [OTHER OPTIONS]\"";
        }

        /**
         * Parses the command-line arguments given to the program.
         *
         * @param args String array of command-line arguments.
         * @return True if the given arguments were valid and help option was not used.
         */
        public boolean parseArguments(String[] args) {
                try {
                        // Check whether help was requested, must be done separately as this.options has
                        // required options
                        // The following only works if help is the first option
                        CommandLine cmdHelp = parser.parse(helpOptions, args, true);
                        cmdHelp = parser.parse(helpOptions, args, true);
                        if (cmdHelp.hasOption("help")) {
                                formatter.printHelp(helpmsg, "Required options: i, o, m (or --config)", options, "");
                                return false;
                        }

                        // Check for --config option or CES_CONFIG_JSON environment variable
                        // (allows bypassing legacy required options i, o, m)
                        Options configCheckOptions = new Options();
                        configCheckOptions.addOption(Option.builder().longOpt("config").hasArg().build());
                        CommandLine configCheck = parser.parse(configCheckOptions, args, true);

                        String environmentConfig = JsonConfigLoader.getEnvironmentConfigJson();
                        boolean environmentConfigPresent = environmentConfig != null;

                        if (configCheck.hasOption("config") || environmentConfigPresent) {
                                if (configCheck.hasOption("config")) {
                                        this.configPath = configCheck.getOptionValue("config");
                                }
                                
                                // Load JSON config into SimulationParameters first
                                // This ensures the base state is set before any other logic
                                JsonConfigLoader.load(this.configPath != null ? this.configPath : environmentConfig);
                                
                                // Use a copy of options without required constraints to parse other passed flags
                                Options laxOptions = new Options();
                                for (Option opt : options.getOptions()) {
                                        Option laxOpt = (Option) opt.clone();
                                        laxOpt.setRequired(false);
                                        laxOptions.addOption(laxOpt);
                                }
                                CommandLine cmd = parser.parse(laxOptions, args, true);
                                setParameters(cmd);
                                return true;
                        }

                        CommandLine cmd = parser.parse(options, args, false);
                        // In case that for some reason user specified the required options and also
                        // used help option
                        if (cmd.hasOption("help")) {
                                formatter.printHelp(helpmsg, "Required options: i, o, m (or --config)", options, "");
                                return false;
                        }
                        setParameters(cmd);
                } catch (ParseException e) {
                        System.out.println(e.getMessage());
                        formatter.printHelp(helpmsg, "Required options: i, o, m (or --config)", options, "");
                        return false;
                }
                return true;
        }

        /**
         * Returns the path to the JSON configuration file if --config was specified.
         *
         * @return Path to config file, or null if not specified
         */
        public String getConfigPath() {
                return this.configPath;
        }

        /**
         * Checks if a configuration file was specified via --config.
         *
         * @return True if --config was provided
         */
        public boolean hasConfig() {
                return this.configPath != null && !this.configPath.isEmpty();
        }

        /**
         * Creates a collection of Option objects that describe the possible options for
         * a command line.
         */
        protected void getOptions() {
                this.options = new Options();
                options.addOption(
                                Option.builder("h")
                                                .longOpt("help")
                                                .hasArg(false)
                                                .desc("Print this help and exit.")
                                                .build());
                options.addOption(
                                Option.builder("i")
                                                .longOpt("input")
                                                .hasArg()
                                                .argName("setting_folder")
                                                .required()
                                                .desc("Path to the setting folder that contains the setting files for the simulation.")
                                                .build());
                options.addOption(
                                Option.builder("o")
                                                .longOpt("output")
                                                .hasArg()
                                                .argName("output_folder")
                                                .required()
                                                .desc("Path to the output folder where the simulation results are saved.")
                                                .build());
                options.addOption(
                                Option.builder("m")
                                                .longOpt("model-folder")
                                                .hasArg()
                                                .argName("model_folder")
                                                .required()
                                                .desc("Path to the folder where the agent models are saved. "
                                                                + "Models are also loaded from this folder during simulation "
                                                                + "if the model files already exist.")
                                                .build());
                options.addOption(
                                Option.builder("s")
                                                .longOpt("seed")
                                                .hasArg()
                                                .argName("seed")
                                                .desc("A random seed for the simulation. "
                                                                + "Use if the simulation results should be reproducible.")
                                                .build());
                options.addOption(
                                Option.builder("T")
                                                .longOpt("train")
                                                .hasArg(false)
                                                .desc("Turn on the training mode.")
                                                .build());
                options.addOption(
                                Option.builder("R")
                                                .longOpt("random-steps")
                                                .hasArg()
                                                .argName("random_decision_steps")
                                                .desc("Determine how many times at the beginning of a simulation each pricing agent decides the price randomly. "
                                                                + "Can be used to increase action exploration during training. Default value is 0.")
                                                .build());
                options.addOption(
                                Option.builder("r")
                                                .longOpt("replay-size")
                                                .hasArg()
                                                .argName("replay_buffer_size")
                                                .desc("The length of the experience replay. Default value is 2000.")
                                                .build());
                options.addOption(
                                Option.builder("b")
                                                .longOpt("batch-size")
                                                .hasArg()
                                                .argName("batch_size")
                                                .desc("The size of a training batch. Default value is 128.")
                                                .build());
                options.addOption(
                                Option.builder("d")
                                                .longOpt("discount-factor")
                                                .hasArg()
                                                .argName("discount_factor")
                                                .desc("The reward discount factor. The value should be in the range [0,1). "
                                                                + "Default value is 0.99.")
                                                .build());
                options.addOption(
                                Option.builder("a")
                                                .longOpt("actorlr")
                                                .hasArg()
                                                .argName("actor_learning_rate")
                                                .desc("The learning rate for actor network. Default value is 0.001.")
                                                .build());
                options.addOption(
                                Option.builder("c")
                                                .longOpt("criticlr")
                                                .hasArg()
                                                .argName("critic_learning_rate")
                                                .desc("The learning rate for critic network. Default value is 0.001.")
                                                .build());
                options.addOption(
                                Option.builder("t")
                                                .longOpt("tau")
                                                .hasArg()
                                                .argName("tau")
                                                .desc("The parameter used for updating the actor and critic target networks. "
                                                                + "Default value is 0.005.")
                                                .build());
                options.addOption(
                                Option.builder("u")
                                                .longOpt("updates")
                                                .hasArg()
                                                .argName("model_updates")
                                                .desc("Determine how many times models are updated during one update event. "
                                                                + "Default value is 1.")
                                                .build());
                options.addOption(
                                Option.builder("N")
                                                .longOpt("noisesd")
                                                .hasArg()
                                                .argName("noise_standard_deviation")
                                                .desc("The standard deviation for a zero-mean Gaussian noise process. "
                                                                + "Used in action exploration. Default value is 0.5. ")
                                                .build());
                options.addOption(
                                Option.builder("D")
                                                .longOpt("noise-decay")
                                                .hasArg()
                                                .argName("noise_decay")
                                                .desc("The rate at which noise is decayed during training. Default value is 1e-6.")
                                                .build());
                options.addOption(
                                Option.builder("S")
                                                .longOpt("stackelberg")
                                                .hasArg(false)
                                                .desc("Use the Myopic Stackelberg pricing agent instead of DDPG.")
                                                .build());
                options.addOption(
                                Option.builder("F")
                                                .longOpt("fixed-price")
                                                .hasArg()
                                                .argName("price")
                                                .desc("Use a constant normalized price in [0,1] for controlled sweeps.")
                                                .build());
                options.addOption(
                                Option.builder("H")
                                                .longOpt("hetero")
                                                .hasArg(false)
                                                .desc("Use heterogeneous server configuration (capacity-differentiated costs).")
                                                .build());
                options.addOption(
                                Option.builder("G")
                                                .longOpt("greedy")
                                                .hasArg(false)
                                                .desc("Use the Load-Proportional pricing agent.")
                                                .build());
                options.addOption(
                                Option.builder("SS")
                                                .longOpt("standard-stackelberg")
                                                .hasArg(false)
                                                .desc("Use the Standard Stackelberg pricing agent.")
                                                .build());
                options.addOption(
                                Option.builder("L")
                                                .longOpt("lyapunov")
                                                .hasArg(false)
                                                .desc("Use the Lyapunov Optimization pricing agent.")
                                                .build());
                options.addOption(
                                Option.builder("V")
                                                .longOpt("lyapunov-v")
                                                .hasArg()
                                                .argName("v_parameter")
                                                .desc("Lyapunov V parameter (default 10.0).")
                                                .build());
                options.addOption(
                                Option.builder()
                                                .longOpt("stackelberg-gamma")
                                                .hasArg()
                                                .argName("gamma")
                                                .desc("Stackelberg congestion penalty coefficient γ (default 1.0).")
                                                .build());
                options.addOption(
                                Option.builder()
                                                .longOpt("greedy-low")
                                                .hasArg()
                                                .argName("low_threshold")
                                                .desc("Low load threshold for Load-Proportional pricing. Default 0.30.")
                                                .build());
                options.addOption(
                                Option.builder()
                                                .longOpt("greedy-high")
                                                .hasArg()
                                                .argName("high_threshold")
                                                .desc("High load threshold for Load-Proportional pricing. Default 0.70.")
                                                .build());
                options.addOption(
                                Option.builder("P")
                                                .longOpt("base-properties")
                                                .hasArg()
                                                .argName("base_properties_file")
                                                .desc("Path to the common simulation_parameters.properties file.")
                                                .build());
                options.addOption(
                                Option.builder("topo")
                                                .longOpt("topology")
                                                .hasArg()
                                                .argName("topology_algorithm")
                                                .desc("The orchestration algorithm to use (C=CENTRALIZED, H=HYBRID, D=DECENTRALIZED).")
                                                .build());
                options.addOption(
                                Option.builder()
                                                .longOpt("load-pattern")
                                                .hasArg()
                                                .argName("multipliers_and_intervals")
                                                .desc("Comma-separated list of multiplier:interval pairs (e.g., 1.0:60,2.0:30).")
                                                .build());
                options.addOption(
                                Option.builder()
                                                .longOpt("config")
                                                .hasArg()
                                                .argName("config_file")
                                                .desc("Path to JSON configuration file. When provided, most other options are optional.")
                                                .build());
        }

        /**
         * Saves the parsed option values into the {@link CesSimulationParameters}
         * class.
         * 
         * @param cmd CommandLine object which represents the list of arguments parsed
         *            based on
         *            an Options object.
         */
        protected void setParameters(CommandLine cmd) {
                if (cmd.hasOption("input")) {
                        CesSimulationParameters.settingFolder = cmd.getOptionValue("input");
                }
                if (cmd.hasOption("output")) {
                        CesSimulationParameters.outputFolder = cmd.getOptionValue("output");
                }
                if (cmd.hasOption("model-folder")) {
                        CesSimulationParameters.modelFolder = cmd.getOptionValue("model-folder");
                }

                if (cmd.hasOption("seed")) {
                        CesSimulationParameters.useSeed = true;
                        CesSimulationParameters.seed = Long.parseLong(cmd.getOptionValue("seed"));
                }

                if (cmd.hasOption("train")) {
                        CesSimulationParameters.train = true;
                }

                if (cmd.hasOption("random-steps")) {
                        CesSimulationParameters.randomDecisionSteps = Math.max(0,
                                        Integer.parseInt(cmd.getOptionValue("random-steps")));
                }

                if (cmd.hasOption("replay-size")) {
                        CesSimulationParameters.replayBufferSize = Math.max(0,
                                        Integer.parseInt(cmd.getOptionValue("replay-size")));
                }

                if (cmd.hasOption("batch-size")) {
                        CesSimulationParameters.batchSize = Math.max(0,
                                        Integer.parseInt(cmd.getOptionValue("batch-size")));
                }

                if (cmd.hasOption("discount-factor")) {
                        CesSimulationParameters.discountFactor = Math.max(0f,
                                        Math.min(1f, Float.parseFloat(cmd.getOptionValue("discount-factor"))));
                }

                if (cmd.hasOption("actorlr")) {
                        CesSimulationParameters.learningRateActor = Math.max(0f,
                                        Float.parseFloat(cmd.getOptionValue("actorlr")));
                }

                if (cmd.hasOption("criticlr")) {
                        CesSimulationParameters.learningRateCritic = Math.max(0f,
                                        Float.parseFloat(cmd.getOptionValue("criticlr")));
                }

                if (cmd.hasOption("tau")) {
                        CesSimulationParameters.tau = Math.max(0f, Float.parseFloat(cmd.getOptionValue("tau")));
                }

                if (cmd.hasOption("updates")) {
                        CesSimulationParameters.modelUpdates = Math.max(1,
                                        Integer.parseInt(cmd.getOptionValue("updates")));
                }

                if (cmd.hasOption("noisesd")) {
                        CesSimulationParameters.noiseSD = Math.max(0f,
                                        Float.parseFloat(cmd.getOptionValue("noisesd")));
                }

                if (cmd.hasOption("noise-decay")) {
                        CesSimulationParameters.noiseDecay = Math.max(0f,
                                        Float.parseFloat(cmd.getOptionValue("noise-decay")));
                }

                if (cmd.hasOption("stackelberg")) {
                        CesSimulationParameters.useStackelberg = true;
                }
                if (cmd.hasOption("fixed-price")) {
                        float fixedPrice = Float.parseFloat(cmd.getOptionValue("fixed-price"));
                        if (!Float.isFinite(fixedPrice) || fixedPrice < 0.0f || fixedPrice > 1.0f) {
                                throw new IllegalArgumentException("--fixed-price must be in [0,1]");
                        }
                        CesSimulationParameters.useFixedPrice = true;
                        CesSimulationParameters.fixedPrice = fixedPrice;
                }
                if (cmd.hasOption("greedy")) {
                        CesSimulationParameters.useLoadProportional = true;
                }
                if (cmd.hasOption("lyapunov")) {
                        CesSimulationParameters.useLyapunov = true;
                }
                if (cmd.hasOption("lyapunov-v")) {
                        CesSimulationParameters.lyapunovV = Math.max(0.1f,
                                        Float.parseFloat(cmd.getOptionValue("lyapunov-v")));
                }
                if (cmd.hasOption("stackelberg-gamma")) {
                        CesSimulationParameters.stackelbergGamma = Math.max(0.0,
                                        Double.parseDouble(cmd.getOptionValue("stackelberg-gamma")));
                }
                if (cmd.hasOption("standard-stackelberg")) {
                        CesSimulationParameters.useStandardStackelberg = true;
                }
                if (cmd.hasOption("hetero")) {
                        CesSimulationParameters.heterogeneousConfig = true;
                }

                if (cmd.hasOption("greedy-low")) {
                        CesSimulationParameters.greedyLowThreshold = Math.max(0f,
                                        Math.min(1f, Float.parseFloat(cmd.getOptionValue("greedy-low"))));
                }

                if (cmd.hasOption("greedy-high")) {
                        CesSimulationParameters.greedyHighThreshold = Math.max(0f,
                                        Math.min(1f, Float.parseFloat(cmd.getOptionValue("greedy-high"))));
                }
                if (CesSimulationParameters.greedyLowThreshold >= CesSimulationParameters.greedyHighThreshold) {
                        if (CesSimulationParameters.greedyLowThreshold >= 1f) {
                                CesSimulationParameters.greedyLowThreshold = Math.max(0f, 1f - 1e-6f);
                                CesSimulationParameters.greedyHighThreshold = 1f;
                        } else {
                                CesSimulationParameters.greedyHighThreshold = Math.min(1f,
                                                CesSimulationParameters.greedyLowThreshold + 1e-6f);
                        }
                }

                if (cmd.hasOption("base-properties")) {
                        CesSimulationParameters.basePropertiesFile = cmd.getOptionValue("base-properties");
                }

                if (cmd.hasOption("topology")) {
                        CesSimulationParameters.topology = cmd.getOptionValue("topology");
                }

                if (cmd.hasOption("load-pattern")) {
                        String patternStr = cmd.getOptionValue("load-pattern");
						fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.loadPatternName = "cli-custom";
                        String[] pairs = patternStr.split(",");
                        double[] multipliers = new double[pairs.length];
                        double[] intervals = new double[pairs.length];
                        for (int i = 0; i < pairs.length; i++) {
                                String[] parts = pairs[i].split(":");
                                multipliers[i] = Double.parseDouble(parts[0]);
                                intervals[i] = Double.parseDouble(parts[1]);
                        }
                        fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.loadPatternMultipliers = multipliers;
                        fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters.loadPatternIntervals = intervals;
                }
        }

}
