import { DEFAULT_DIRECTION, DIRECTIONS, type Direction } from '../constants.ts';

export function parseDirection(value: string | undefined): Direction {
  const direction = value ?? DEFAULT_DIRECTION;
  if (!DIRECTIONS.includes(direction as Direction)) {
    throw new Error(`--direction must be one of ${DIRECTIONS.join(', ')}`);
  }
  return direction as Direction;
}
