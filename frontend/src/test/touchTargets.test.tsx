import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { Button } from '../components/ui/Button'
import { PasswordField, SelectField, TextField } from '../components/ui/Field'

/*
 * Phones get 44px touch targets (h-11) on the shared controls; from 640px the
 * established desktop sizes are kept. jsdom applies no CSS, so these check the classes;
 * the real sizes are measured in the browser by the UX baseline capture.
 */

test('buttons are 44px tall on phones, their desktop sizes from 640px', () => {
  render(
    <>
      <Button>Default</Button>
      <Button size="sm">Small</Button>
    </>,
  )
  expect(screen.getByRole('button', { name: 'Default' })).toHaveClass('h-11', 'sm:h-9')
  expect(screen.getByRole('button', { name: 'Small' })).toHaveClass('h-11', 'sm:h-8')
})

test('text, select and password fields are 44px tall on phones, 40px from 640px', () => {
  render(
    <>
      <TextField label="Title" />
      <SelectField label="Room">
        <option>Classroom</option>
      </SelectField>
      <PasswordField label="Password" />
    </>,
  )
  expect(screen.getByLabelText('Title')).toHaveClass('h-11', 'sm:h-10')
  expect(screen.getByLabelText('Room')).toHaveClass('h-11', 'sm:h-10')
  expect(screen.getByLabelText('Password')).toHaveClass('h-11', 'sm:h-10')
  // The Show toggle fills the field's height and is at least 44px wide on phones.
  expect(screen.getByRole('button', { name: 'Show password' })).toHaveClass('inset-y-0', 'min-w-11', 'sm:inset-y-0.5')
})
