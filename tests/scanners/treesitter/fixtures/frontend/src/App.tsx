import axios from "axios";
export function App() {
  axios.get("https://third-party.example.org/ping");
  return <div/>;
}
