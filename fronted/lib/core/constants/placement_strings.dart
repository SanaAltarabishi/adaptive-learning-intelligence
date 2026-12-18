/// Texts of the fixed level test.
abstract final class PlacementStrings {
  static const waitingTitle = 'Your level test is being prepared';
  static const waitingHint =
      'It is built from your material and checked before you see it. This page opens it as soon as it is ready.';
  static String progress(int answered, int total) => '$answered of $total answered';
  static const submit = 'Submit test';
  static const submitting = 'Submitting…';
  static const answerAll = 'Answer every question to submit';
  static const resultTitle = 'Your level';
  static String score(int correct, int total) => '$correct of $total correct';
  static const byTopic = 'By topic';
  static const levelHint = 'Questions and explanations will start at the right difficulty for you.';
}
