import test from 'node:test';
import assert from 'node:assert/strict';
import '../tools/film/film.js';

const picture = (...parts) => parts.flatMap(([n, ...rgb]) => Array(n).fill([...rgb, 255]).flat());

test('a time is read and written like on the player', () => {
  assert.equal(film._.seconds('1:32.5'), 92.5);
  assert.equal(film._.seconds(40), 40);
  assert.equal(film._.clock(92.5), '1:32.5');
  assert.equal(film._.clock(59.97), '1:00');
  assert.equal(film._.clock(120), '2:00');
});

test('the light of a picture: how bright, how much of it, which colours', () => {
  assert.deepEqual(film._.light(picture([100, 0, 0, 0])), { bright: 0, lit: 0, colours: [] });
  assert.deepEqual(film._.light(picture([100, 255, 255, 255])), { bright: 100, lit: 100, colours: ['white'] });
  const stage = film._.light(picture([80, 0, 0, 0], [15, 0, 0, 255], [5, 255, 0, 0]));
  assert.equal(stage.lit, 20);
  assert.deepEqual(stage.colours, ['blue', 'red']);
});

test('a dark film is measured against its own brightest moment', () => {
  assert.deepEqual(film._.relative([0, 2, 10, 5]), [0, 20, 100, 50]);
  assert.deepEqual(film._.relative([0, 0]), [0, 0]);
});

test('the bass per second, with what nobody heard filled from before', () => {
  const got = film._.perSecond(new Float64Array([4, 0, 9]), new Float64Array([2, 0, 3]));
  assert.deepEqual(got, [2, null, 3]);
  assert.deepEqual(film._.gaps(got), [2, 2, 3]);
  assert.deepEqual(film._.gaps([null, 5]), [0, 5]);
});
