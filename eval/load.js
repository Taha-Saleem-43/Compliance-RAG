import http from 'k6/http';
import { check, sleep } from 'k6';
import { SharedArray } from 'k6/data';
const questions = new SharedArray('questions', () => open('./questions.jsonl').trim().split('\n').map(x => JSON.parse(x).question));
export const options = {vus: Number(__ENV.USERS || 1), duration: __ENV.DURATION || '60s', summaryTrendStats: ['avg','p(50)','p(95)','p(99)']};
export default function () {
  const question = questions[(__VU + __ITER) % questions.length];
  const res = http.post('http://router:8000/query', JSON.stringify({question}), {headers:{'Content-Type':'application/json'},timeout:'100s'});
  check(res, {'query completed': r => r.status === 200 && typeof r.json('abstained') === 'boolean'});
  sleep(0.2);
}

