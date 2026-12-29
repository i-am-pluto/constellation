export const NOT_FOUND = 'ENOENT';
export const ALREADY_EXISTS = 'EEXIST';
export const SQLITE_ERROR = 'ERR_SQLITE_ERROR';

export const errorCode = (error: unknown): string | undefined => (error as NodeJS.ErrnoException).code;
export const errorMessage = (error: unknown): string => (error as Error).message;
