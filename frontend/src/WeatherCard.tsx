import type { Weather } from './live'

interface Props {
  weather: Weather | null
  onStorm: (on: boolean) => void
}

export function WeatherCard({ weather, onStorm }: Props) {
  const storm = weather?.storm ?? null
  return (
    <section className={storm ? 'weather replay' : 'weather'} aria-label="Weather">
      <p className="weather-source">
        {storm ? `Replay: ${storm}` : 'Live weather'}
        {weather?.at && <time>{weather.at}</time>}
      </p>
      {weather?.total != null ? (
        <>
          <p className="weather-total">
            <strong>{weather.total} mm</strong> {weather.word}
          </p>
          <p className="weather-note">
            Rain over 24 h, next 6 included. {weather.now} mm in the last hour.
          </p>
        </>
      ) : (
        !weather?.problem && <p className="weather-note">Checking the rain…</p>
      )}
      {weather?.problem && <p className="weather-problem">{weather.problem}</p>}
      <button className="button small" onClick={() => onStorm(!storm)}>
        {storm ? 'Back to live' : 'Replay 2023 cyclone'}
      </button>
    </section>
  )
}
