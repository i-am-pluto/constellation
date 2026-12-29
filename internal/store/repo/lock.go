package repo

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"

	"constellation/internal/model"
)

// Lock waits for the context repo's write lock, so writers take turns also when they use different
// indexes. unlock releases it; so does the end of the process.
func Lock(contextDir string) (unlock func() error, err error) {
	file, err := os.OpenFile(filepath.Join(contextDir, model.LockFile), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0o666)
	if errors.Is(err, syscall.ELOOP) {
		err = ErrLink
	}
	if err != nil {
		return nil, fmt.Errorf("%s: %w", model.LockFile, err)
	}
	if err := syscall.Flock(int(file.Fd()), syscall.LOCK_EX); err != nil {
		file.Close()
		return nil, fmt.Errorf("%s: %w", model.LockFile, err)
	}
	return file.Close, nil
}
