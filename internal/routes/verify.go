package routes

import (
	"context"
	"os"
	"os/signal"
	"syscall"

	"constellation/internal/service/query"
	"constellation/internal/service/verify"
)

func verifyCommands() []Command {
	return []Command{
		{Name: "verify", Group: "Look up", synopsis: "<app> [role|app]",
			Summary: "the app's read-only commands and which can be run; runs nothing",
			min:     1, max: 2, flags: contextOnly, Run: verifyListCommand},
		{Name: "verify run", Group: "Look up", synopsis: "<app> <command>",
			Summary: "runs one of them, exactly as recorded, without a shell; it comes from the context repo, so ask first",
			min:     2, max: 2, flags: contextOnly, Run: verifyRunCommand},
	}
}

func verifyListCommand(args []string, f Flags) error {
	return answer(f, func(x *query.Index) (any, error) {
		if err := currentApps(x, args[:1]); err != nil {
			return nil, err
		}
		only := ""
		if len(args) > 1 {
			only = args[1]
		}
		return verify.List(x, args[0], only, f.value("context"))
	})
}

func verifyRunCommand(args []string, f Flags) error {
	var found verify.Runnable
	// The index is closed again before the command runs.
	if err := withFreshIndex(f, func(x *query.Index) (err error) {
		// Only the app may be ".": the command is matched as given.
		if err := currentApps(x, args[:1]); err != nil {
			return err
		}
		found, err = verify.Find(x, args[0], args[1])
		return err
	}); err != nil {
		return err
	}
	// The command is in a session of its own, so a signal to cstl has to be passed on.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM, syscall.SIGHUP)
	defer stop()
	out, err := found.Run(ctx)
	if err != nil {
		return err
	}
	return printJSON(out)
}
