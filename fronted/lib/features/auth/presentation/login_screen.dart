import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/config.dart';
import '../../../core/constants/app_strings.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_tokens.dart';
import '../../../core/widgets/starfield_background.dart';
import '../application/login_controller.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _obscure = true;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  void _submit(LoginController controller, {required bool signUp}) {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    controller.submit(
      email: _email.text,
      password: _password.text,
      signUp: signUp,
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(loginControllerProvider);
    final controller = ref.read(loginControllerProvider.notifier);

    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [AppColors.primarySoft, AppColors.canvas],
          ),
        ),
        child: SafeArea(
          child: StarfieldBackground(
            child: Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(AppSpacing.xl),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 420),
                  child: Form(
                    key: _formKey,
                    child: AutofillGroup(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const _Brand(),
                          const SizedBox(height: AppSpacing.xxl),
                          TextFormField(
                            controller: _email,
                            enabled: !state.busy,
                            keyboardType: TextInputType.emailAddress,
                            textInputAction: TextInputAction.next,
                            autofillHints: const [AutofillHints.email],
                            validator: (v) => (v == null ||
                                    v.trim().isEmpty ||
                                    !v.contains('@'))
                                ? AppStrings.emailInvalid
                                : null,
                            decoration: const InputDecoration(
                              labelText: AppStrings.email,
                              prefixIcon: Icon(Icons.mail_outline_rounded),
                            ),
                          ),
                          const SizedBox(height: AppSpacing.md),
                          TextFormField(
                            controller: _password,
                            enabled: !state.busy,
                            obscureText: _obscure,
                            textInputAction: TextInputAction.done,
                            autofillHints: const [AutofillHints.password],
                            onFieldSubmitted: (_) =>
                                _submit(controller, signUp: false),
                            validator: (v) => (v == null || v.isEmpty)
                                ? AppStrings.passwordRequired
                                : null,
                            decoration: InputDecoration(
                              labelText: AppStrings.password,
                              prefixIcon:
                                  const Icon(Icons.lock_outline_rounded),
                              suffixIcon: IconButton(
                                onPressed: () =>
                                    setState(() => _obscure = !_obscure),
                                icon: Icon(
                                  _obscure
                                      ? Icons.visibility_outlined
                                      : Icons.visibility_off_outlined,
                                ),
                              ),
                            ),
                          ),
                          if (state.error != null)
                            _Message(
                                text: state.error!, color: AppColors.danger),
                          if (state.info != null)
                            _Message(
                                text: state.info!, color: AppColors.success),
                          const SizedBox(height: AppSpacing.xl),
                          FilledButton(
                            onPressed: state.busy
                                ? null
                                : () => _submit(controller, signUp: false),
                            child: state.busy
                                ? const SizedBox.square(
                                    dimension: 22,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2.5,
                                      color: Colors.white,
                                    ),
                                  )
                                : const Text(AppStrings.signIn),
                          ),
                          const SizedBox(height: AppSpacing.sm),
                          TextButton(
                            onPressed: state.busy
                                ? null
                                : () => _submit(controller, signUp: true),
                            child: const Text(AppStrings.createAccount),
                          ),
                          if (kDebugMode) ...[
                            const SizedBox(height: AppSpacing.lg),
                            const Text(
                              'API: ${AppConfig.apiBaseUrl}',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                  fontSize: 11, color: AppColors.inkFaint),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _Brand extends StatelessWidget {
  const _Brand();
  @override
  Widget build(BuildContext context) => Column(
        children: [
          Container(
            width: 72,
            height: 72,
            decoration: BoxDecoration(
              color: AppColors.primary,
              borderRadius: BorderRadius.circular(AppRadius.lg),
            ),
            child:
                const Icon(Icons.school_rounded, color: Colors.white, size: 38),
          ),
          const SizedBox(height: AppSpacing.lg),
          const Text(AppStrings.appName,
              style: TextStyle(fontSize: 26, fontWeight: FontWeight.w800)),
          const SizedBox(height: AppSpacing.xs),
          const Text(AppStrings.tagline,
              style: TextStyle(color: AppColors.inkSoft)),
        ],
      );
}

class _Message extends StatelessWidget {
  const _Message({required this.text, required this.color});
  final String text;
  final Color color;
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: AppSpacing.md),
        child: Text(text, style: TextStyle(color: color)),
      );
}
