import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// These come from index.html, which the tests don't load.
document.documentElement.lang = 'en'
document.title = 'Chennai flood relief control room'

// jsdom has no dialogs yet.
HTMLDialogElement.prototype.showModal = function showModal() {
  this.open = true
}
HTMLDialogElement.prototype.close = function close() {
  this.open = false
  this.dispatchEvent(new Event('close'))
}

afterEach(cleanup)
